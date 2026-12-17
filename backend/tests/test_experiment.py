"""Offline runner, saved artifacts and the separation of simulated from real results."""

import json
import re

import pytest

from conftest import TENANT
from disputeos.cli import main
from disputeos.experiment import (
    ExperimentConfig,
    load_config,
    load_runs,
    performance_report,
    replay,
    run_experiment,
)
from disputeos.labels import load_dataset_labels
from disputeos.llm import FakeLLM, LLMResponse
from disputeos.loader import CASE_DIRS, REPO_ROOT, DataError, load_dataset, load_packet
from disputeos.prompt import build_prompt
from disputeos.results import (
    Claim,
    Contradiction,
    ExecutionOrigin,
    MissingItem,
    ModelAnalysis,
    RunRecord,
    TokenUsage,
)
from disputeos.safety import check_analysis, escalation_gate

EXAMPLE = REPO_ROOT / "evaluations" / "examples" / "variant_a_simulated_pilot"


@pytest.fixture(scope="module")
def saved(tmp_path_factory):
    return run_experiment(load_config(), tmp_path_factory.mktemp("runs") / "pilot")


def as_real(run):
    """Rewrite a record as if a real model had produced it. Exists only in this test."""
    values = json.loads(run.model_dump_json())
    values.update(
            execution_origin="REAL_LLM", model_id="some-provider-model", provider="anthropic"
        )
    return RunRecord.model_validate_json(json.dumps(values))


def test_runner_saves_one_traceable_record_per_case(saved):
    runs = load_runs(saved / "runs.jsonl")
    manifest = json.loads((saved / "manifest.json").read_text())
    assert [r.case_id for r in runs] == sorted(load_dataset())
    assert {r.execution_origin for r in runs} == {ExecutionOrigin.SIMULATED}
    assert {r.experiment_id for r in runs} == {manifest["experiment_id"]}
    assert manifest["execution_origin"] == "SIMULATED" and "SIMULATED" in manifest["note"]
    assert manifest["cases_run"] == 12 and manifest["stopped_early"] is None


def test_simulated_runs_never_enter_performance_reporting(saved):
    runs = load_runs(saved / "runs.jsonl")
    report = performance_report(runs)
    assert report["eligible_runs"] == 0 and report["excluded_simulated_runs"] == 12
    assert report["metrics"] is None
    assert json.loads((saved / "summary.json").read_text())["llm_performance"] == report
    mixed = performance_report([*runs, as_real(runs[0])])
    assert (mixed["eligible_runs"], mixed["excluded_simulated_runs"]) == (1, 12)


@pytest.mark.parametrize(
    "change",
    [{"execution_origin": "REAL_LLM"}, {"model_id": "some-provider-model"}],
)
def test_fake_run_cannot_be_relabelled_as_real(saved, change):
    run = load_runs(saved / "runs.jsonl")[0]
    with pytest.raises(ValueError, match="must be SIMULATED"):
        RunRecord.model_validate_json(json.dumps({**json.loads(run.model_dump_json()), **change}))


def test_replay_does_not_change_the_origin(saved, capsys):
    view = replay(saved / "runs.jsonl", "PNR-001")
    assert (view.presentation_mode, view.run.execution_origin) == ("REPLAY", "SIMULATED")
    assert "presentation_mode" not in (saved / "runs.jsonl").read_text()
    assert main(["show-run", str(saved / "runs.jsonl"), "PNR-001"]) == 0
    output = capsys.readouterr().out
    assert output.startswith("SIMULATED") and "HUMAN REVIEW REQUIRED" in output


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"dataset": "calibration"}, "dataset"),
        ({"dataset": "holdout"}, "dataset"),
        ({"provider": "anthropic"}, "provider"),
    ],
)
def test_config_refuses_reserved_data_and_real_providers(tmp_path, change, message):
    raw = {**json.loads(load_config().model_dump_json()), **change}
    path = tmp_path / "config.json"
    path.write_text(json.dumps(raw))
    with pytest.raises(DataError, match=message):
        load_config(path)


def test_real_client_is_refused_before_any_call(tmp_path):
    class RealClient(FakeLLM):
        model_id = "some-provider-model"
        origin = ExecutionOrigin.REAL_LLM

    client = RealClient()
    with pytest.raises(DataError, match="not authorized"):
        run_experiment(load_config(), tmp_path / "out", client)
    assert client.requests == [] and not (tmp_path / "out").exists()


def test_experiment_stops_at_its_token_budget(tmp_path):
    raw = {**json.loads(load_config().model_dump_json()), "max_experiment_tokens": 100}
    usage = TokenUsage(input_tokens=40, output_tokens=20)
    client = FakeLLM([LLMResponse(text="{}", usage=usage)] * 12)
    out = run_experiment(
        ExperimentConfig.model_validate_json(json.dumps(raw)), tmp_path / "out", client
    )
    manifest = json.loads((out / "manifest.json").read_text())
    assert (manifest["cases_run"], manifest["cases_planned"]) == (1, 12)
    assert manifest["stopped_early"] == "the budget cannot cover another model call"
    assert client.requests == []  # Refused before the call, not noticed after it.


def test_existing_results_are_not_overwritten(saved):
    with pytest.raises(DataError, match="already exists"):
        run_experiment(load_config(), saved)


# --- Labels stay out of model input ----------------------------------------------------


# --- The shared checks accept grounded text --------------------------------------------


# --- The published example -----------------------------------------------------------------


def test_example_run_is_valid_simulated_and_current():
    runs = load_runs(EXAMPLE / "runs.jsonl")
    manifest = json.loads((EXAMPLE / "manifest.json").read_text())
    assert len(runs) == manifest["cases_run"] == 12
    for run in runs:
        assert run.execution_origin is ExecutionOrigin.SIMULATED
        prompt = build_prompt(load_packet(TENANT, run.case_id))
        assert run.prompt_sha256 == prompt.prompt_sha256
        assert run.packet_sha256 == prompt.packet_sha256
