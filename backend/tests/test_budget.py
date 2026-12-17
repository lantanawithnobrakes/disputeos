"""Offline safeguards a real provider will need: budget, errors and model versions."""

import json

import pytest

from conftest import TENANT
from disputeos.budget import Budget, reservation_tokens
from disputeos.experiment import ExperimentConfig, load_config, load_runs, run_experiment
from disputeos.llm import FakeLLM, LLMRejected, LLMResponse, LLMUnavailable
from disputeos.loader import load_packet
from disputeos.results import TokenUsage
from disputeos.variant_a import run_variant_a
from pilot_script import ACTION
from test_variant_a import CONFIG, answer

PACKET = load_packet(TENANT, "PNR-002")


def run(client, budget=None, **changes):
    config = CONFIG.model_copy(update=changes)
    return run_variant_a(
        PACKET, client, config, experiment_id="EXP-test", dataset="pilot",
        sleep=lambda _: None, budget=budget,
    )  # fmt: skip


def one_call() -> int:
    """The reservation for the pilot case used here."""
    client = FakeLLM([answer()])
    run(client)
    return reservation_tokens(client.requests[0])


def usage(total: int) -> TokenUsage:
    return TokenUsage(input_tokens=total - 1, output_tokens=1)


def test_reservation_covers_input_bytes_and_the_output_limit():
    client = FakeLLM([answer()])
    run(client)
    request = client.requests[0]
    sent = request.system + request.user + json.dumps(request.output_schema)
    assert reservation_tokens(request) == len(sent.encode()) + request.max_output_tokens


def test_call_that_does_not_fit_is_never_made():
    client, budget = FakeLLM([answer()]), Budget(one_call() - 1, 10)
    record = run(client, budget)
    assert client.requests == [] and record.attempts == ()
    assert record.result.reason_codes == ("EXECUTION_LIMIT_EXHAUSTED",)
    assert budget.refused and budget.charged_tokens == 0


def test_retry_is_checked_against_what_is_left():
    """A failed call has unknown usage, so it keeps its whole reservation."""
    client = FakeLLM([LLMUnavailable("busy"), answer()])
    budget = Budget(one_call() + 1, 10)
    record = run(client, budget)
    assert len(client.requests) == len(record.attempts) == 1
    assert record.result.reason_codes == ("EXECUTION_LIMIT_EXHAUSTED",)
    assert budget.charged_tokens == one_call()
    assert budget.report()["calls_charged_at_reservation"] == 1


def test_call_limit_covers_retries():
    client = FakeLLM([LLMUnavailable("busy"), answer()])
    record = run(client, Budget(10**9, 1))
    assert len(client.requests) == 1
    assert record.result.reason_codes == ("EXECUTION_LIMIT_EXHAUSTED",)


def test_successful_retry_leaves_no_failure_on_record():
    record = run(FakeLLM([LLMUnavailable("busy"), answer()]), Budget(10**9, 10))
    assert record.issues == () and record.result.recommended_action == ACTION


def test_reported_usage_replaces_the_reservation():
    budget = Budget(10**9, 10)
    run(FakeLLM([LLMResponse(text=answer(), usage=usage(500))]), budget)
    assert budget.charged_tokens == 500 and budget.calls_over_reservation == 0


def test_usage_above_the_reservation_is_counted_and_charged():
    """The budget cannot prevent this; it can only show it and stop what follows."""
    budget = Budget(one_call() + 10, 10)
    run(FakeLLM([LLMResponse(text=answer(), usage=usage(10**7))]), budget)
    assert budget.charged_tokens == 10**7 and budget.calls_over_reservation == 1
    assert not budget.reserve(1)


def test_late_answer_still_counts_its_usage(monkeypatch):
    clock = iter([0.0, 0.0, 500.0, 500.0, 500.0])
    monkeypatch.setattr("disputeos.variant_a.time.monotonic", lambda: next(clock, 500.0))
    budget = Budget(10**9, 10)
    client = FakeLLM([LLMResponse(text=answer(), usage=usage(700))])
    record = run(client, budget, max_attempts=1)
    assert record.attempts[0].outcome == "TIMEOUT" and record.attempts[0].usage == usage(700)
    assert budget.charged_tokens == 700


@pytest.mark.parametrize(
    "error",
    [LLMRejected("401: key sk-test-SECRET rejected"), RuntimeError("sk-test-SECRET")],
)
def test_provider_error_text_is_not_saved(error):
    record = run(FakeLLM([error]))
    assert "SECRET" not in record.model_dump_json()
    assert record.attempts[0].error


def test_reported_model_version_is_recorded():
    record = run(FakeLLM([LLMResponse(text=answer(), model="fake-deterministic-v1.0.3")]))
    assert record.attempts[0].reported_model == "fake-deterministic-v1.0.3"
    assert run(FakeLLM([answer()])).attempts[0].reported_model is None


def test_experiment_stops_between_cases_and_reports_the_budget(tmp_path):
    raw = {**json.loads(load_config().model_dump_json()), "max_experiment_calls": 3}
    config = ExperimentConfig.model_validate_json(json.dumps(raw))
    out = run_experiment(config, tmp_path / "out")
    runs = load_runs(out / "runs.jsonl")
    assert [len(r.attempts) for r in runs] == [1, 1, 1, 0]
    assert runs[-1].result.reason_codes == ("EXECUTION_LIMIT_EXHAUSTED",)
    budget = json.loads((out / "summary.json").read_text())["budget"]
    assert budget["calls"] == budget["calls_charged_at_reservation"] == 3
