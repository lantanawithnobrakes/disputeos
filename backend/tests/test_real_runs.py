"""Authorization, money limits and stopping rules around runs with a real model.

No model is called. A stand-in client reports prices and usage.
"""

import json
import subprocess
import sys
from datetime import timedelta

import pytest

from disputeos import llm, real
from disputeos.budget import Budget
from disputeos.cli import main
from disputeos.experiment import load_config, load_runs, run_experiment
from disputeos.llm import FakeLLM, LLMRejected, LLMResponse, LLMUnavailable
from disputeos.loader import DataError
from disputeos.results import CostBasis, TokenUsage
from disputeos.runs import config_sha256

CONFIG = real.load_real_config()
ONE_VARIANT = CONFIG.model_copy(update={"variants": CONFIG.variants[:1]})
KEY = "sk-ant-api03-not-a-real-key"
USAGE = TokenUsage(input_tokens=30_000, output_tokens=2_000)


class PricedFake(FakeLLM):
    """Still simulated, but its calls have a price."""

    pricing = CONFIG.pricing


def permitted(config):
    return real.authorize(config, config_sha256(config))


def play(config, tmp_path, *script):
    client = PricedFake(script or None)
    out = real.run_real(config, permitted(config), tmp_path / "out", client)
    files = [json.loads((out / f"{name}.json").read_text()) for name in ("manifest", "summary")]
    return load_runs(out / "runs.jsonl"), *files, client


# --- Nothing real happens by default ------------------------------------------------------


def test_default_paths_load_neither_the_sdk_nor_labels():
    code = (
        "import sys, disputeos.cli, disputeos.real, disputeos.store, disputeos.otel\n"
        "from disputeos.experiment import load_config\n"
        "assert load_config().provider == 'fake'\n"
        "bad = {'anthropic', 'httpx2', 'google.protobuf', 'disputeos.labels'} & set(sys.modules)\n"
        "assert not bad, bad"
    )
    subprocess.run([sys.executable, "-c", code], check=True)


def test_authorization_is_bound_to_the_exact_configuration(tmp_path):
    allowed = permitted(CONFIG)
    dearer = CONFIG.model_copy(update={"max_cost_usd": "50.00"})
    client = PricedFake()
    for config, permission in ((CONFIG, None), (dearer, allowed)):
        with pytest.raises(DataError, match="authorization"):
            real.run_real(config, permission, tmp_path / "out", client)
    with pytest.raises(DataError, match="not authorized"):
        real.authorize(CONFIG, "yes")
    assert client.requests == [] and not (tmp_path / "out").exists()


def test_paid_calls_are_switched_off(monkeypatch, capsys):
    """Even with a key and a correct authorization, nothing can reach a paid service."""
    monkeypatch.setattr(real, "_sdk_version", lambda: real.SDK_VERSION)
    monkeypatch.setenv(real.KEY_VARIABLE, KEY)
    assert llm.PAID_CALLS_ENABLED is False
    assert not results()["Paid calls"].passed
    with pytest.raises(DataError, match="disabled"):
        real.connect(CONFIG)
    assert main(["run-real", "--authorize", config_sha256(CONFIG)]) == 1
    assert "Paid calls: disabled" in capsys.readouterr().err


def test_command_line_needs_the_authorization_and_passes_preflight_first(monkeypatch, capsys):
    monkeypatch.delenv(real.KEY_VARIABLE, raising=False)
    with pytest.raises(SystemExit):
        main(["run-real"])
    assert main(["run-real", "--authorize", "0" * 64]) == 1
    assert "not authorized" in capsys.readouterr().err
    assert main(["run-real", "--authorize", config_sha256(CONFIG)]) == 1
    assert "preflight failed" in capsys.readouterr().err


# --- Preflight ----------------------------------------------------------------------------


def results(config=CONFIG, environ=None, today=CONFIG.pricing.checked_on):
    checks = real.preflight(config, {real.KEY_VARIABLE: KEY, **(environ or {})}, today)
    return {check.name: check for check in checks}


def test_preflight_passes_and_never_shows_the_key(monkeypatch):
    monkeypatch.setattr(real, "_sdk_version", lambda: real.SDK_VERSION)
    monkeypatch.setattr(llm, "PAID_CALLS_ENABLED", True)  # Off in the project.
    checks = results()
    assert all(check.passed for check in checks.values())
    assert KEY not in "".join(check.model_dump_json() for check in checks.values())


@pytest.mark.parametrize(
    ("name", "changes"),
    [
        ("API key", {"environ": {real.KEY_VARIABLE: ""}}),
        ("API key", {"environ": {real.KEY_VARIABLE: "sk-ant-oat01-a-subscription-token"}}),
        ("Environment", {"environ": {"ANTHROPIC_LOG": "debug"}}),
        ("Environment", {"environ": {"ANTHROPIC_CUSTOM_HEADERS": "a: b"}}),
        ("Prices", {"today": CONFIG.pricing.checked_on + timedelta(days=31)}),
        ("Prices", {"today": CONFIG.pricing.checked_on - timedelta(days=1)}),
        ("Cases", {"config": CONFIG.model_copy(update={"dataset": "pilot"})}),
        ("Budget", {"config": CONFIG.model_copy(update={"max_cost_usd": "0.10"})}),
    ],
)
def test_preflight_names_what_is_wrong(monkeypatch, name, changes):
    if name == "Cases":
        monkeypatch.setattr(real, "escalation_gate", lambda packet: "DEADLINE_EXPIRED")
    check = results(**changes)[name]
    assert not check.passed and "oat01" not in check.detail


def test_smoke_config_is_small_comparable_and_priced():
    assert len(CONFIG.case_ids) * len(CONFIG.variants) == 9
    assert {case_id[:3] for case_id in CONFIG.case_ids} == {"PNR", "DUP", "SUB"}
    assert [v.variant_id for v in CONFIG.variants] == ["A", "B", "C"]
    assert len({(v.max_attempts, v.max_output_tokens, v.timeout_s) for v in CONFIG.variants}) == 1
    assert CONFIG.pricing.source.startswith("https://platform.claude.com/")


# --- Money ----------------------------------------------------------------------------------


def test_money_budget_reserves_first_and_stops_at_its_limit():
    budget = Budget(10**9, 100, max_cost_microusd=1_000)
    assert budget.reserve(10, 600)
    assert not budget.reserve(10, 401) and budget.refused
    assert budget.charged_microusd == 600 and budget.calls == 1


def test_a_call_dearer_than_its_worst_case_ends_everything():
    budget = Budget(10**9, 100, max_cost_microusd=10**9)
    reserved = CONFIG.pricing.reserve(10, 10)
    assert budget.reserve(20, reserved)
    budget.settle(20, USAGE, CONFIG.pricing.charge(reserved, USAGE))
    assert budget.overrun and not budget.reserve(1, 1)


def test_unknown_usage_is_charged_at_the_worst_case():
    cost = CONFIG.pricing.charge(777, None)
    assert (cost.charged_microusd, cost.basis) == (777, CostBasis.RESERVATION)


def test_prices_are_exact_and_rounded_up():
    prices = CONFIG.pricing.model_copy(update={"cache_read_usd_per_mtok": "0.1"})
    one_cached = TokenUsage(input_tokens=1, output_tokens=0, cache_read_tokens=1)
    assert prices.charge(0, one_cached).charged_microusd == 1  # A tenth of a unit, rounded up.
    assert prices.charge(0, USAGE).charged_microusd == 30_000 * 2 + 2_000 * 10


# --- Whole experiments ----------------------------------------------------------------------


def test_plan_runs_all_variants_of_a_case_on_the_same_facts(tmp_path):
    runs, manifest, summary, _ = play(
        CONFIG.model_copy(update={"max_cost_usd": "50.00"}), tmp_path
    )
    assert [(r.case_id, r.variant_id) for r in runs] == [
        (case_id, letter) for case_id in CONFIG.case_ids for letter in "ABC"
    ]
    for case_id in CONFIG.case_ids:
        same = [r for r in runs if r.case_id == case_id]
        assert len({r.packet_sha256 for r in same}) == len({r.model_id for r in same}) == 1
    assert (manifest["runs_planned"], manifest["runs_saved"]) == (9, 9)
    assert manifest["stopped_early"] is None and len(manifest["environment"]["code_sha256"]) == 64
    assert manifest["config"]["pricing"]["source"] and manifest["note"].startswith("SIMULATED")
    # The fake reports no usage, so every call stays charged at its worst case.
    charged = sum(a.cost.charged_microusd for r in runs for a in r.attempts)
    assert summary["budget"]["charged_cost_usd"] == f"{charged / 1e6:.6f}"


def test_experiment_stops_when_the_money_is_gone(tmp_path):
    small = ONE_VARIANT.model_copy(update={"max_cost_usd": "0.30"})
    runs, manifest, summary, client = play(small, tmp_path)
    assert len(client.requests) == 1 and len(runs) == 2
    assert runs[1].attempts == () and runs[1].result.reason_codes == ("EXECUTION_LIMIT_EXHAUSTED",)
    assert manifest["stopped_early"] == "the budget cannot cover another model call"
    assert float(summary["budget"]["charged_cost_usd"]) <= 0.30


def test_reported_usage_frees_the_rest_of_a_reservation(tmp_path):
    answers = [LLMResponse(text="{}", usage=USAGE)] * 3
    runs, manifest, summary, _ = play(
        ONE_VARIANT.model_copy(update={"max_cost_usd": "0.50"}), tmp_path, *answers
    )
    assert len(runs) == 3 and manifest["stopped_early"] is None
    assert summary["budget"]["charged_cost_usd"] == "0.240000"


def test_permanent_failure_is_not_paid_for_again(tmp_path):
    runs, manifest, _, client = play(ONE_VARIANT, tmp_path, LLMRejected(note="HTTP 401"))
    assert len(runs) == len(client.requests) == 1
    assert manifest["stopped_early"].endswith("LLMRejected: HTTP 401")


def test_two_runs_without_an_answer_stop_the_experiment(tmp_path, monkeypatch):
    quick = ONE_VARIANT.variants[0].model_copy(update={"retry_delay_s": 0, "max_attempts": 1})
    config = ONE_VARIANT.model_copy(update={"variants": (quick,)})
    runs, manifest, *_ = play(config, tmp_path, LLMUnavailable(), LLMUnavailable())
    assert len(runs) == 2 and "two runs in a row" in manifest["stopped_early"]


def test_interruption_keeps_finished_runs(tmp_path):
    class Interrupted(PricedFake):
        def complete(self, request):
            if len(self.requests) == 1:
                raise KeyboardInterrupt
            return super().complete(request)

    with pytest.raises(KeyboardInterrupt):
        real.run_real(ONE_VARIANT, permitted(ONE_VARIANT), tmp_path / "out", Interrupted())
    manifest = json.loads((tmp_path / "out" / "manifest.json").read_text())
    assert (manifest["runs_saved"], manifest["stopped_early"]) == (1, "interrupted")
    assert len(load_runs(tmp_path / "out" / "runs.jsonl")) == 1


def test_offline_runner_still_has_no_money_in_it(tmp_path):
    out = run_experiment(load_config(), tmp_path / "out")
    assert "max_cost_usd" not in json.loads((out / "summary.json").read_text())["budget"]
    assert all(a.cost is None for r in load_runs(out / "runs.jsonl") for a in r.attempts)
