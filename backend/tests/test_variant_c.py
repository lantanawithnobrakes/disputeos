"""Variant C with scripted fakes: what the model may change, and what it may not.

The scripts are written by hand. These tests show how the system reacts, not how well a
model reads documents.
"""

import json
import subprocess
import sys

import pytest

from conftest import TENANT
from disputeos.cli import main
from disputeos.experiment import load_config, load_runs, run_experiment
from disputeos.llm import FakeLLM, LLMRejected
from disputeos.loader import CASE_DIRS, REPO_ROOT, load_dataset, load_packet
from disputeos.prompt import TASK_FILE, build_prompt
from disputeos.results import RunRecord
from disputeos.safety import check_analysis
from disputeos.scenarios import CONFIG_FILES, SCENARIO_FILES, Step, load_scenarios, respond
from disputeos.scenarios import run_scenario as play
from disputeos.trace import check_trace, load_traces
from disputeos.variant_a import run_variant_a
from disputeos.variant_b import run_variant_b
from disputeos.variant_c import run_variant_c
from pilot_script import ACTION, HYBRID_SCRIPT as SCRIPT

CONFIG = load_config(CONFIG_FILES["C"]).variant
SCENARIOS = {scenario.name: scenario for scenario in load_scenarios(SCENARIO_FILES["C"])}
READ, RECORD, FINAL = SCRIPT[:3], SCRIPT[3], SCRIPT[4]
# Answers that do not follow from the ledger of the scripted case.
OTHER_ANSWERS = [
    {"recommended_action": action}
    if action != "ESCALATE"
    else {
        "recommended_action": action,
        "reason_codes": ["MISSING_CRITICAL_EVIDENCE"],
        "draft_response": None,
    }
    for action in ("PREPARE_DEFENSE", "RECOMMEND_ACCEPT", "ESCALATE")
    if action != ACTION
]


def run(*script, case_id="PNR-002", dataset="pilot", **limits):
    steps = [respond(n, s) if isinstance(s, Step) else s for n, s in enumerate(script, start=1)]
    client = FakeLLM(steps)
    result = run_variant_c(
        load_packet(TENANT, case_id, CASE_DIRS[dataset]),
        client,
        CONFIG.model_copy(update=limits),
        experiment_id="EXP-test",
        dataset=dataset,
        sleep=lambda _: None,
    )
    check_trace(result.trace)
    return result, client


def record(**change):
    """The scripted assessment of PNR-R4 with some arguments changed."""
    (name, arguments) = RECORD.calls[0]
    return Step(calls=((name, {**arguments, **change}),))


def final(**change):
    return Step(answer={**FINAL.answer, **change})


def last_reply(client):
    return json.loads(client.requests[-1].turns[-1].replies[-1].content)


def spans(result, kind):
    return [span for span in result.trace if span.kind == kind]


# --- Whole runs -------------------------------------------------------------------------


@pytest.mark.parametrize("name", SCENARIOS)
def test_scenario_ends_as_documented(name):
    scenario = SCENARIOS[name]
    result = play(scenario, "C")
    run_span, saved = result.trace[0], result.record
    assert run_span.termination == scenario.expected_termination
    assert saved.result.recommended_action == scenario.expected_action
    assert saved.result.human_review_required is True
    assert saved.execution_origin == "SIMULATED"
    assert saved.decision_origin == run_span.decision_origin
    assert RunRecord.model_validate_json(saved.model_dump_json()) == saved
    if saved.decision_source == "VALIDATED_OUTPUT":
        packet = load_packet(TENANT, saved.case_id, CASE_DIRS[saved.dataset])
        assert check_analysis(packet, saved.result) == ()


def test_expected_origins_and_codes():
    """Who decided is recorded for each scenario, with the source of every code."""
    found = {}
    for name in SCENARIOS:
        saved = play(SCENARIOS[name], "C").record
        triggers = saved.decision.triggers if saved.decision else ()
        sources = [(t.code.value, t.origin.value) for t in triggers]
        found[name] = (saved.decision_origin.value, sources)
    scripted = run(*SCRIPT)[0].record
    assert (scripted.decision_origin, scripted.decision.triggers) == ("HYBRID", ())
    assert found["accept-settled-by-records"] == ("DETERMINISTIC", [])
    assert found["policy-overrides-the-model"] == (
        "DETERMINISTIC",
        [("PARTIAL_REFUND", "DETERMINISTIC")],
    )
    assert found["unreliable-record-is-disputed"] == (
        "HYBRID",
        [("MISSING_CRITICAL_EVIDENCE", "LLM")],
    )
    assert found["no-decision-rule-applies"] == (
        "HYBRID",
        [("NO_APPLICABLE_DECISION_RULE", "LLM")],
    )
    assert found["open-requirement-not-assessed"][0] == "FAIL_SAFE"


def test_gate_ends_the_run_without_a_model_call():
    result = play(SCENARIOS["gate-without-model-call"], "C")
    saved = result.record
    assert (saved.decision_source, saved.decision_origin) == ("SAFETY_GATE", "DETERMINISTIC")
    assert saved.attempts == () and saved.raw_output is None
    assert saved.ledger is None and saved.decision is None
    assert len(result.trace) == 1


def test_overridden_recommendation_stays_visible():
    saved = play(SCENARIOS["policy-overrides-the-model"], "C").record
    assert json.loads(saved.raw_output)["recommended_action"] == "RECOMMEND_ACCEPT"
    assert saved.decision.model_action == "RECOMMEND_ACCEPT"
    assert saved.result.draft_response is None
    assert any("The model recommended RECOMMEND_ACCEPT" in x for x in saved.result.next_actions)
    refund = saved.result.claims[0]
    assert "already refunded" in refund.statement and refund.policy_refs[0].item == "PARTIAL_REFUND"


@pytest.mark.parametrize("dataset", ["pilot", "development", "challenge"])
def test_unscripted_fake_never_gets_a_recommendation(dataset):
    """The fixed fake escalates everything, so no run may end in anything else."""
    for case_id in load_dataset(CASE_DIRS[dataset]):
        packet = load_packet(TENANT, case_id, CASE_DIRS[dataset])
        result = run_variant_c(packet, FakeLLM(), CONFIG, experiment_id="EXP-t", dataset=dataset)
        check_trace(result.trace)
        assert result.record.result.recommended_action == "ESCALATE"


# --- What the model may write -----------------------------------------------------------


def test_assessment_keeps_the_entry_it_follows():
    result, client = run(*READ, RECORD, FINAL)
    entry = result.record.ledger.entry("PNR-R4")
    assert (entry.status, entry.origin) == ("SATISFIED", "LLM")
    assert entry.replaces.status == "UNEVALUATED"
    assert entry.policy_version == "0.3.1"
    others = [e for e in result.record.ledger.entries if e.requirement_id != "PNR-R4"]
    assert {e.origin for e in others} == {"DETERMINISTIC"}
    assert last_reply(client)["data"]["recorded"] == {
        "requirement_id": "PNR-R4",
        "status": "SATISFIED",
    }


LINE = {"source_id": "EVD-4502-4", "lines": "L7"}


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"requirement_id": "PNR-R3", "status": "CONTRADICTED"}, "records say SATISFIED"),
        (
            {"requirement_id": "PNR-R3", "status": "MISSING", "evidence_refs": []},
            "needs the source that disagrees",
        ),
        ({"requirement_id": "DUP-R1"}, "unknown requirement"),
        ({"status": "UNEVALUATED"}, "status"),
        ({"evidence_refs": []}, "needs an evidence reference"),
        ({"evidence_refs": [LINE]}, "needs a quote"),
        ({"evidence_refs": [{**LINE, "quote": "I never got it"}]}, "quote"),
        ({"evidence_refs": [{"source_id": "EVD-4502-3", "field": "title"}]}, "never read"),
        ({"evidence_refs": [{"source_id": "EVD-9999-1", "field": "title"}]}, "EVD-9999-1"),
        ({"explanation": "It arrived on 2026-09-30."}, "2026-09-30 is not in the cited sources"),
        ({"explanation": "The customer is lying."}, "unsafe wording"),
        ({"ambiguity": "CONFLICTING_EVIDENCE"}, "escalation code"),
        ({"run_id": "RUN-1"}, "run_id"),
    ],
)
def test_unfounded_assessment_is_refused_and_changes_nothing(change, message):
    result, client = run(*READ, record(**change), RECORD, FINAL)
    refused = json.loads(client.requests[-2].turns[-1].replies[-1].content)
    assert refused["error"] == "INVALID_ARGUMENTS" and message in refused["message"]
    assert len([s for s in spans(result, "ASSESSMENT") if s.origin == "LLM"]) == 1
    assert result.record.result.recommended_action == ACTION  # After the good call.


def test_model_may_revise_its_own_assessment():
    change = {"status": "MISSING", "evidence_refs": [], "explanation": "Nothing confirms receipt."}
    result, _ = run(*READ, RECORD, record(**change), final(
        recommended_action="ESCALATE", reason_codes=["MISSING_CRITICAL_EVIDENCE"],
        missing_evidence=[{"requirement_id": "PNR-R4", "note": "Nothing confirms receipt."}],
        draft_response=None,
    ))  # fmt: skip
    steps = [s.changes[0] for s in spans(result, "ASSESSMENT")[1:]]
    assert [(c.before, c.after) for c in steps] == [
        ("UNEVALUATED", "SATISFIED"),
        ("SATISFIED", "MISSING"),
    ]
    assert result.record.result.reason_codes == ("MISSING_CRITICAL_EVIDENCE",)


# --- When the model and the records disagree --------------------------------------------


@pytest.mark.parametrize("answer", OTHER_ANSWERS)
def test_answer_that_does_not_follow_from_the_ledger_fails_closed(answer):
    result, _ = run(*READ, RECORD, final(**answer))
    saved = result.record
    assert (saved.decision_source, saved.decision_origin) == ("FAILURE", "FAIL_SAFE")
    assert saved.result.reason_codes == ("INVALID_MODEL_OUTPUT",)
    assert any(f"the ledger gives {ACTION}" in issue for issue in saved.issues)
    assert saved.decision.action == ACTION  # Kept for the audit, not delivered.


def test_model_can_always_add_a_reason_to_escalate():
    result, _ = run(*READ, RECORD, final(
        recommended_action="ESCALATE", reason_codes=["AMBIGUOUS_LINKAGE"], draft_response=None,
    ))  # fmt: skip
    saved = result.record
    assert saved.result.reason_codes == ("AMBIGUOUS_LINKAGE",)
    assert (saved.decision_origin, saved.decision.triggers[0].origin) == ("HYBRID", "LLM")


def test_reported_contradiction_always_becomes_a_conflict():
    sides = [
        {"source_id": "EVD-4502-2", "lines": "L13", "quote": "Refund entries: none"},
        {"source_id": "EVD-4502-4", "lines": "L7", "quote": "the grinder came yesterday"},
    ]
    result, _ = run(*READ, RECORD, final(
        recommended_action="ESCALATE", reason_codes=["MISSING_CRITICAL_EVIDENCE"],
        contradictions=[{"description": "Two sources disagree.", "evidence_refs": sides}],
        draft_response=None,
    ))  # fmt: skip
    assert result.record.result.reason_codes == ("CONFLICTING_EVIDENCE",)


def test_answer_may_cite_only_what_was_read():
    claim = {"statement": "An order exists.", "policy_refs": [],
             "evidence_refs": [{"source_id": "EVD-4502-3", "field": "title"}]}  # fmt: skip
    result, _ = run(*READ, RECORD, final(claims=[claim]))
    assert result.record.result.reason_codes == ("INVALID_MODEL_OUTPUT",)
    assert "claim 1: EVD-4502-3 was cited but never read" in result.record.issues


def test_combined_result_passes_the_shared_checks_too(monkeypatch):
    def wrong(card, analysis, decision):
        return analysis.model_copy(update={"case_id": "PNR-001"})

    monkeypatch.setattr("disputeos.variant_c._combine", wrong)
    result, _ = run(*READ, RECORD, FINAL)
    assert result.record.result.reason_codes == ("INVALID_MODEL_OUTPUT",)


def test_derived_codes_come_from_the_ledger_not_from_the_model():
    """The model calls it a gap. The records show a refund and no gap."""
    script = SCENARIOS["policy-overrides-the-model"].script
    answer = {**script[-1].answer, "recommended_action": "ESCALATE", "draft_response": None,
              "reason_codes": ["MISSING_CRITICAL_EVIDENCE"]}  # fmt: skip
    result, _ = run(*script[:-1], Step(answer=answer), case_id="DUP-001")
    assert result.record.result.reason_codes == ("PARTIAL_REFUND",)


def test_provider_failure_keeps_the_ledger_but_decides_nothing():
    result, _ = run(*READ, LLMRejected("secret text"))
    saved = result.record
    assert saved.result.reason_codes == ("TOOL_FAILURE",) and saved.decision is None
    assert saved.decision_origin == "FAIL_SAFE" and saved.ledger is not None
    assert "secret" not in saved.model_dump_json()


def test_limits_of_the_shared_loop_apply():
    result, _ = run(READ[0], max_turns=1)
    assert result.record.result.reason_codes == ("EXECUTION_LIMIT_EXHAUSTED",)
    result, _ = run(*READ, RECORD, max_tool_calls=7)  # The assessment is the eighth call.
    assert result.trace[0].termination == "TOOL_CALL_LIMIT"
    assert result.record.ledger.entry("PNR-R4").status == "UNEVALUATED"


# --- Traces and records -----------------------------------------------------------------


def test_trace_shows_who_changed_the_ledger_and_why_the_case_was_decided():
    result, _ = run(*READ, RECORD, FINAL)
    root = result.trace[0].span_id
    first, second = spans(result, "ASSESSMENT")
    assert (first.sequence, first.parent_span_id, first.origin) == (1, root, "DETERMINISTIC")
    assert all(change.before is None for change in first.changes) and len(first.changes) == 6
    assert second.origin == "LLM" and second.changes[0].source_ids == ("EVD-4502-4",)
    (decision,) = spans(result, "DECISION")
    assert decision.parent_span_id == spans(result, "MODEL_CALL")[-1].span_id
    assert (decision.action, decision.origin) == (ACTION, "HYBRID")
    final_state = {c.requirement_id: c.after for c in decision.ledger}
    assert final_state == {e.requirement_id: e.status for e in result.record.ledger.entries}


def test_record_cannot_hide_who_decided():
    saved = run(*READ, RECORD, FINAL)[0].record
    raw = json.loads(saved.model_dump_json())
    for change in (
        {"decision_origin": "MODEL"},
        {"decision_origin": "DETERMINISTIC"},
        {"ledger": None},
        {"decision": None},
        {"variant_id": "B"},
        {"result": {**raw["result"], **OTHER_ANSWERS[0]}},
    ):
        with pytest.raises(ValueError):
            RunRecord.model_validate_json(json.dumps({**raw, **change}))


# --- Fair comparison and isolation ------------------------------------------------------


def test_all_variants_share_packet_policy_task_and_output_contract():
    packet = load_packet(TENANT, "PNR-002")
    options = {"experiment_id": "EXP-t", "dataset": "pilot"}
    names = {"A": run_variant_a, "B": run_variant_b, "C": run_variant_c}
    records, requests = {}, {}
    for name, runner in names.items():
        config = load_config(
            REPO_ROOT / "evaluations" / "configs" / f"variant_{name.lower()}_offline.json"
        )
        client = FakeLLM()
        made = runner(packet, client, config.variant, **options)
        records[name], requests[name] = getattr(made, "record", made), client.requests[0]
    for field in ("packet_sha256", "policies", "prompt_version"):
        assert len({getattr(r, field) for r in records.values()}) == 1
    task = TASK_FILE.read_text(encoding="utf-8").strip()
    assert all(r.system.startswith(task) for r in requests.values())
    assert len({json.dumps(r.output_schema) for r in requests.values()}) == 1
    tools = {name: {t.name for t in r.tools} for name, r in requests.items()}
    assert tools["A"] == set() and tools["C"] - tools["B"] == {"record_assessment"}
    assert records["A"].decision_origin == records["B"].decision_origin == "MODEL"
    assert requests["A"].user == build_prompt(packet).user


def test_assessment_context_repeats_no_free_text_of_the_case():
    """Documents, claims and free-text fields must reach the model only as marked data."""
    for dataset in ("pilot", "development", "challenge"):
        for case_id in load_dataset(CASE_DIRS[dataset]):
            packet = load_packet(TENANT, case_id, CASE_DIRS[dataset])
            client = FakeLLM()
            run_variant_c(packet, client, CONFIG, experiment_id="EXP-t", dataset=dataset)
            if not client.requests:
                continue
            user, case = client.requests[0].user, packet.case
            texts = [case.dispute.claim_text, *(o.item_summary for o in case.orders)]
            texts += [e.terms_version for e in case.subscription_events if e.terms_version]
            texts += [x for d in case.documents for x in d.content.splitlines() if len(x) > 12]
            assert not [text for text in texts if text in user]


def test_labels_are_out_of_reach():
    code = (
        "import sys, disputeos.variant_c, disputeos.assess, disputeos.decide, disputeos.cli;"
        "print([m for m in sys.modules if m in ('disputeos.labels', 'disputeos.benchmark')])"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert done.stdout.strip() == "[]"


# --- Saved runs -------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["variant_c_simulated_pilot", "variant_c_scripted_scenarios"])
def test_published_examples_are_valid_current_and_simulated(name):
    folder = REPO_ROOT / "evaluations" / "examples" / name
    runs, traces = load_runs(folder / "runs.jsonl"), load_traces(folder / "traces.jsonl")
    assert {r.run_id for r in runs} == set(traces)
    for saved in runs:
        assert saved.execution_origin == "SIMULATED" and saved.variant_id == "C"
        assert saved.prompt_version == CONFIG.prompt_version
        assert {p.version for p in saved.policies} <= {"0.3.1"}
