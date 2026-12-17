"""Saved runs on their way to people: storage, human review, replay files and trace export."""

import json
import sqlite3

import pytest

from conftest import TENANT
from disputeos import __version__, otel
from disputeos.cli import main
from disputeos.experiment import load_runs
from disputeos.loader import REPO_ROOT, DataError
from disputeos.real import REAL_NOTE, load_real_config
from disputeos.replay import ReplayBundle, build_bundle
from disputeos.results import Attempt, AttemptOutcome, RunRecord, TokenUsage
from disputeos.store import CaseView, ReviewDecision, Store
from disputeos.trace import load_traces

EXAMPLES = REPO_ROOT / "evaluations" / "examples"
PILOT = EXAMPLES / "variant_c_simulated_pilot"
RUNS = load_runs(PILOT / "runs.jsonl")
RUN = next(r for r in RUNS if r.case_id == "DUP-001")


@pytest.fixture
def store(tmp_path):
    store = Store(tmp_path / "review.db")
    assert store.import_directory(PILOT) == len(RUNS)
    return store


def decide(store, decision=ReviewDecision.CONFIRMED, reason="Agrees with the records.", **change):
    values = {"tenant_id": TENANT, "run_id": RUN.run_id, "reviewer": "analyst-1", **change}
    return store.review(decision=decision, reason=reason, **values)


# --- Storage and review -------------------------------------------------------------------


def test_run_is_returned_exactly_as_saved(store):
    found = store.run(TENANT, RUN.run_id)
    assert found.run == RUN and found.reviews == ()
    assert found.trace == load_traces(PILOT / "traces.jsonl")[RUN.run_id]
    assert store.import_directory(PILOT) == 0  # Importing again adds nothing.


def test_reviews_form_a_history_and_leave_the_run_alone(store):
    before = store.run(TENANT, RUN.run_id)
    decide(store)
    decide(store, ReviewDecision.REJECTED, "The refund was overlooked.")
    decide(store, ReviewDecision.ESCALATED, "A lead has to decide.", reviewer="lead-1")
    view = store.case(TENANT, "DUP-001")
    (item,) = view.runs
    assert item.run == before.run and item.run_sha256 == before.run_sha256
    assert [(r.decision, r.reviewer) for r in item.reviews] == [
        ("CONFIRMED", "analyst-1"), ("REJECTED", "analyst-1"), ("ESCALATED", "lead-1"),
    ]  # fmt: skip
    assert {r.run_sha256 for r in item.reviews} == {before.run_sha256}
    assert item.reviews[0].reviewed_at <= item.reviews[-1].reviewed_at
    assert CaseView.model_validate_json(view.model_dump_json()) == view


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE runs SET record = '{}'",
        "DELETE FROM runs",
        "UPDATE reviews SET decision = 'REJECTED'",
        "DELETE FROM reviews",
        "INSERT INTO reviews VALUES (9, 'RUN-x', 'x', 'PAID', 'why', 'me', 'now')",
    ],
)
def test_database_refuses_changes_to_history(store, statement):
    decide(store)
    with sqlite3.connect(store.path) as db, pytest.raises(sqlite3.IntegrityError):
        db.execute(statement)


def test_altered_run_is_noticed(store):
    with sqlite3.connect(store.path) as db:
        db.execute("DROP TRIGGER runs_no_UPDATE")
        db.execute("UPDATE runs SET record = replace(record, 'ESCALATE', 'RECOMMEND_ACCEPT')")
    with pytest.raises(DataError, match="changed after it was saved"):
        store.run(TENANT, RUN.run_id)


def test_same_run_id_with_other_content_is_refused(store):
    raw = json.loads(RUN.model_dump_json())
    raw["duration_ms"] += 1
    with pytest.raises(DataError, match="other content"):
        store.save_run(RunRecord.model_validate_json(json.dumps(raw)))


def test_another_tenant_sees_and_reviews_nothing(store):
    with pytest.raises(DataError, match="no run"):
        store.run("tenant_other", RUN.run_id)
    with pytest.raises(DataError, match="no run"):
        decide(store, tenant_id="tenant_other")
    with pytest.raises(DataError):
        store.case("tenant_other", "DUP-001")


@pytest.mark.parametrize("change", [{"reason": "  "}, {"reviewer": "x y"}])
def test_review_needs_a_reason_and_a_reviewer_id(store, change):
    with pytest.raises(DataError, match="invalid review"):
        decide(store, **change)
    assert store.run(TENANT, RUN.run_id).reviews == ()


def test_review_from_the_command_line(store, capsys):
    db = ["--db", str(store.path)]
    review = ["review-run", RUN.run_id, "--decision", "REJECTED", "--reason", "Check the refund."]
    assert main([*review, "--reviewer", "analyst-1", *db]) == 0
    assert main(["history", "DUP-001", *db]) == 0
    shown = capsys.readouterr().out
    assert "SIMULATED" in shown and "EVIDENCE LEDGER" in shown
    assert "REJECTED by analyst-1" in shown and "Check the refund." in shown


# --- Replay files -------------------------------------------------------------------------


def test_replay_file_is_complete_and_marked(tmp_path):
    out = tmp_path / "replay.json"
    assert main(["export-replay", str(PILOT), "--out", str(out)]) == 0
    bundle = ReplayBundle.model_validate_json(out.read_text())
    assert (bundle.execution_origin, bundle.presentation_mode) == ("SIMULATED", "REPLAY")
    assert bundle.notice.startswith("SIMULATED")
    assert {c.case.dispute.case_id for c in bundle.cases} == {r.case_id for r in RUNS}
    assert [item.run for item in bundle.runs] == list(RUNS) and all(i.trace for i in bundle.runs)
    assert not {"expected_action", "scenario_family", "reviewer"} & set(out.read_text().split('"'))
    assert main(["export-replay", str(PILOT), "--out", str(out)]) == 1  # Never overwrites.


def test_replay_file_cannot_mix_or_relabel_origins():
    raw = json.loads(build_bundle(PILOT).model_dump_json())
    with pytest.raises(ValueError, match="must have its execution_origin"):
        relabelled = {**raw, "execution_origin": "REAL_LLM", "notice": REAL_NOTE}
        ReplayBundle.model_validate_json(json.dumps(relabelled))
    with pytest.raises(ValueError, match="notice"):
        ReplayBundle.model_validate_json(json.dumps({**raw, "notice": "Real results."}))


def test_published_exports_match_their_runs():
    source, exports = EXAMPLES / "variant_c_scripted_scenarios", EXAMPLES / "exports"
    bundle = ReplayBundle.model_validate_json((exports / "replay_simulated.json").read_text())
    assert bundle == build_bundle(source)
    traces = json.loads((exports / "phoenix_traces_simulated.json").read_text())
    traces["resourceSpans"][0]["scopeSpans"][0]["scope"]["version"] = __version__
    assert traces == json.loads(json.dumps(otel.export_directory(source)))


# --- Trace export -------------------------------------------------------------------------


def exported(payload):
    (resource,) = payload["resourceSpans"]
    (scope,) = resource["scopeSpans"]

    def plain(attributes):
        return {a["key"]: next(iter(a["value"].values())) for a in attributes}

    spans = [{**s, "attributes": plain(s["attributes"])} for s in scope["spans"]]
    return plain(resource["resource"]["attributes"]), spans


def test_export_keeps_every_step_and_its_place():
    project, spans = exported(otel.export_directory(EXAMPLES / "variant_c_scripted_scenarios"))
    assert project["openinference.project.name"] == "disputeos-simulated"
    original = load_traces(EXAMPLES / "variant_c_scripted_scenarios" / "traces.jsonl")
    steps = {s.span_id: s for trace in original.values() for s in trace}
    assert {s["spanId"] for s in spans} == set(steps)
    for span in spans:
        source = steps[span["spanId"]]
        assert span.get("parentSpanId") == source.parent_span_id
        assert span["status"]["code"] == (1 if source.status == "OK" else 2)
        length = int(span["endTimeUnixNano"]) - int(span["startTimeUnixNano"])
        assert length == source.duration_ms * 1_000_000
    for trace in original.values():  # Siblings appear in the order in which they happened.
        starts = [int(s["startTimeUnixNano"]) for s in spans if s["spanId"] in
                  {step.span_id for step in trace if step.kind == "MODEL_CALL"}]  # fmt: skip
        assert starts == sorted(set(starts))
    kinds = {s["attributes"]["openinference.span.kind"] for s in spans}
    assert kinds == {"AGENT", "LLM", "TOOL", "CHAIN", "GUARDRAIL"}
    roots = [s["attributes"] for s in spans if "parentSpanId" not in s]
    assert {r["disputeos.decision_origin"] for r in roots} >= {"HYBRID", "DETERMINISTIC"}


def test_export_holds_no_prompt_answer_or_case_text():
    text = json.dumps(otel.export_directory(EXAMPLES / "variant_c_scripted_scenarios"))
    runs = load_runs(EXAMPLES / "variant_c_scripted_scenarios" / "runs.jsonl")
    for run in runs:
        assert not run.raw_output or json.dumps(run.raw_output)[1:-1] not in text
        for claim in run.result.claims:
            assert claim.statement not in text


def test_export_reports_usage_and_cost_only_where_known():
    trace = load_traces(PILOT / "traces.jsonl")[RUN.run_id]
    usage = TokenUsage(
        input_tokens=90, output_tokens=20, cache_read_tokens=30, reasoning_tokens=5
    )
    cost = load_real_config().pricing.charge(10**6, usage)
    known = Attempt(outcome=AttemptOutcome.COMPLETED, duration_ms=5, usage=usage, cost=cost)
    changed = [
        s.model_copy(update={"usage": known.usage, "cost": known.cost})
        if s.kind == "MODEL_CALL" and s.turn == 1 else s
        for s in trace
    ]  # fmt: skip
    _, spans = exported(otel.to_otlp([tuple(changed)], [RUN]))
    first, second, *_ = [
        s["attributes"] for s in spans if s["attributes"]["openinference.span.kind"] == "LLM"
    ]
    assert first["llm.token_count.prompt"] == "90" and first["llm.token_count.total"] == "110"
    assert first["llm.token_count.prompt_details.cache_read"] == "30"
    assert first["llm.token_count.completion_details.reasoning"] == "5"
    assert first["llm.cost.total"] == cost.charged_microusd / 1e6
    assert not [name for name in second if name.startswith(("llm.token", "llm.cost"))]


def test_binary_form_carries_the_same_spans():
    service = pytest.importorskip("opentelemetry.proto.collector.trace.v1.trace_service_pb2")
    payload = otel.export_directory(PILOT)
    request = service.ExportTraceServiceRequest.FromString(otel.encode(payload))
    decoded = request.resource_spans[0].scope_spans[0].spans
    original = payload["resourceSpans"][0]["scopeSpans"][0]["spans"]
    assert [s.span_id.hex() for s in decoded] == [s["spanId"] for s in original]
    assert [s.trace_id.hex() for s in decoded] == [s["traceId"] for s in original]


@pytest.mark.parametrize("endpoint", ["http://example.com/v1/traces", "https://127.0.0.1/v1"])
def test_traces_are_sent_to_this_computer_only(endpoint):
    with pytest.raises(DataError, match="this computer"):
        otel.send({"resourceSpans": []}, endpoint)
