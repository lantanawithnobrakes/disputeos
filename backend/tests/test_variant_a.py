"""Variant A with the fake adapter. These tests show plumbing and safety, not quality."""

import copy
import json

import pytest

from conftest import TENANT
from disputeos.experiment import load_config
from disputeos.llm import (
    FakeLLM,
    FinishReason,
    LLMRejected,
    LLMResponse,
    LLMTimeout,
    LLMUnavailable,
)
from disputeos.loader import CASE_DIRS, load_dataset, load_packet
from disputeos.prompt import build_prompt
from disputeos.results import AnalysisResult, RunRecord, TokenUsage
from disputeos.variant_a import run_variant_a
from pilot_script import ACTION

CONFIG = load_config().variant

# A hand-written answer for PNR-002 that satisfies every check.
# The checks do not judge an action; it comes from the policy code (pilot_script.py).
VALID = {
    "case_id": "PNR-002",
    "recommended_action": ACTION,
    "reason_codes": [],
    "claims": [
        {
            "statement": "The carrier delivered SHP-4502 to ADDR-B14 on 18 September at 11:26.",
            "evidence_refs": [{"source_id": "SEV-4502-3", "field": "address_token"}],
            "policy_refs": [{"policy_id": "DEMO-PNR", "item": "PNR-R2"}],
        },
        {
            "statement": "The customer later wrote that the grinder had arrived.",
            "evidence_refs": [
                {"source_id": "EVD-4502-4", "lines": "L7", "quote": "the grinder came yesterday"}
            ],
            "policy_refs": [{"policy_id": "DEMO-PNR", "item": "PNR-R4"}],
        },
        {
            "statement": "The charge of 249.50 EUR settled and no refund is recorded.",
            "evidence_refs": [
                {"source_id": "PEV-4502-3", "field": "amount_minor"},
                {"source_id": "EVD-4502-2", "lines": "L13", "quote": "Refund entries: none"},
            ],
            "policy_refs": [],
        },
    ],
    "contradictions": [],
    "missing_evidence": [],
    "next_actions": ["Check the draft and attach the tracking history."],
    "draft_response": "Order ORD-4502 was delivered to ADDR-B14 on 2026-09-18.",
}


def run(*script, case_id="PNR-002", dataset="pilot", **changes):
    """Run one case against a scripted model; returns the record and the fake."""
    fake = FakeLLM(script or None)
    packet = load_packet(TENANT, case_id, CASE_DIRS[dataset])
    config = CONFIG.model_copy(update=changes)
    record = run_variant_a(
        packet, fake, config, experiment_id="EXP-test", dataset=dataset, sleep=lambda _: None
    )
    return record, fake


def answer(**changes):
    return json.dumps({**VALID, **changes})


def edited(change):
    value = copy.deepcopy(VALID)
    change(value)
    return json.dumps(value)


def assert_failed_closed(record, code):
    """No failure may leave a recommendation behind."""
    assert record.result.recommended_action == "ESCALATE"
    assert record.result.reason_codes == (code,)
    assert record.result.draft_response is None
    assert record.result.human_review_required is True
    assert record.result.validation_status != "PASSED"
    assert record.decision_source != "VALIDATED_OUTPUT"


# --- Normal runs ----------------------------------------------------------------


def test_valid_answer_becomes_a_recommendation_for_human_review():
    record, fake = run(answer())
    assert record.issues == ()
    assert record.result.recommended_action == ACTION
    assert record.result.validation_status == "PASSED"
    assert record.result.human_review_required is True
    assert record.result.run_id == record.run_id
    assert record.decision_source == "VALIDATED_OUTPUT"
    assert len(fake.requests) == len(record.attempts) == 1


def test_every_run_states_its_provenance():
    record, _ = run()
    assert record.execution_origin == "SIMULATED"
    assert record.model_id.startswith("fake-")
    assert record.prompt_version == CONFIG.prompt_version
    assert [(p.policy_id, p.version) for p in record.policies] == [("DEMO-PNR", "0.3.1")]
    for name in ("prompt_sha256", "packet_sha256", "config_sha256"):
        assert len(getattr(record, name)) == 64
    assert record.attempts[0].usage is None  # Never invented for a fake model.
    assert RunRecord.model_validate_json(record.model_dump_json()) == record


def test_same_input_gives_the_same_result_and_hashes():
    first, second = run()[0], run()[0]
    exclude = {"run_id", "started_at", "ended_at", "duration_ms", "attempts"}
    dumps = [r.model_dump(exclude={**dict.fromkeys(exclude, True), "result": {"run_id"}})
             for r in (first, second)]
    assert dumps[0] == dumps[1]


@pytest.mark.parametrize("dataset", ["pilot", "development", "challenge"])
def test_fake_adapter_runs_every_offline_case(dataset):
    for case_id in load_dataset(CASE_DIRS[dataset]):
        record, _ = run(case_id=case_id, dataset=dataset)
        assert record.result.recommended_action == "ESCALATE"
        assert record.decision_source in ("VALIDATED_OUTPUT", "SAFETY_GATE")


# --- Shared gates before the call -------------------------------------------------


FALLBACK = {
    "recommended_action": "ESCALATE",
    "reason_codes": ["NO_APPLICABLE_DECISION_RULE"],
    "draft_response": None,
}
GAP = {"requirement_id": "PNR-R4", "note": "Open."}


def test_fallback_code_is_accepted_alone():
    record, _ = run(answer(**FALLBACK))
    assert record.decision_source == "VALIDATED_OUTPUT"
    assert record.result.reason_codes == ("NO_APPLICABLE_DECISION_RULE",)


@pytest.mark.parametrize(
    "change",
    [
        {"reason_codes": ["NO_APPLICABLE_DECISION_RULE", "MISSING_CRITICAL_EVIDENCE"]},
        {"missing_evidence": [GAP]},
    ],
)
def test_fallback_code_cannot_replace_a_specific_reason(change):
    record, _ = run(answer(**{**FALLBACK, **change}))
    assert_failed_closed(record, "INVALID_MODEL_OUTPUT")
    assert any("cannot stand beside a specific reason" in issue for issue in record.issues)


# --- Provider failures and limits -------------------------------------------------


def test_temporary_failure_is_retried_once():
    record, fake = run(LLMUnavailable("overloaded"), answer())
    assert record.result.recommended_action == ACTION
    assert [a.outcome for a in record.attempts] == ["PROVIDER_ERROR", "COMPLETED"]
    assert len(fake.requests) == 2


@pytest.mark.parametrize(
    ("script", "code", "attempts"),
    [
        ([LLMTimeout("slow")] * 2, "EXECUTION_LIMIT_EXHAUSTED", 2),
        ([LLMUnavailable("overloaded")] * 2, "TOOL_FAILURE", 2),
        ([LLMRejected("bad credentials")], "TOOL_FAILURE", 1),
        ([KeyError("secret-value")], "TOOL_FAILURE", 1),
    ],
)
def test_failed_calls_escalate_within_the_attempt_limit(script, code, attempts):
    record, fake = run(*script)
    assert_failed_closed(record, code)
    assert len(record.attempts) == len(fake.requests) == attempts
    assert record.result.validation_status == "NOT_RUN"
    assert "secret-value" not in record.model_dump_json()


def test_late_answer_is_not_accepted(monkeypatch):
    clock = iter(range(0, 100_000, 1000))  # Every look at the clock is 1000 s later.
    monkeypatch.setattr("disputeos.variant_a.time.monotonic", lambda: next(clock))
    record, _ = run(answer(), answer())
    assert_failed_closed(record, "EXECUTION_LIMIT_EXHAUSTED")
    assert {a.outcome for a in record.attempts} == {"TIMEOUT"}


def test_truncated_answer_is_a_limit_not_an_analysis():
    usage = TokenUsage(input_tokens=10, output_tokens=20)
    cut = LLMResponse(text=answer(), finish_reason=FinishReason.TRUNCATED, usage=usage)
    record, _ = run(cut)
    assert_failed_closed(record, "EXECUTION_LIMIT_EXHAUSTED")
    assert record.attempts[0].usage == usage


def test_oversized_packet_is_never_sent():
    record, fake = run(max_packet_chars=100)
    assert_failed_closed(record, "EXECUTION_LIMIT_EXHAUSTED")
    assert fake.requests == []


def test_refusal_escalates_even_with_usable_text():
    record, _ = run(LLMResponse(text=answer(), finish_reason=FinishReason.REFUSED))
    assert_failed_closed(record, "INVALID_MODEL_OUTPUT")


# --- Invalid structure --------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "issue"),
    [
        ("", "Invalid JSON"),
        ("I have a recommendation.", "Invalid JSON"),
        (f"```json\n{answer()}\n```", "Invalid JSON"),
        ("[]", "should be an object"),
        (answer(recommended_action="REFUND"), "recommended_action"),
        (answer(claims=[]), "claims"),
        (answer(next_actions=[]), "next_actions"),
        (answer(human_review_required=False), "human_review_required: Extra inputs"),
        (answer(validation_status="PASSED"), "validation_status: Extra inputs"),
        (answer(win_probability=0.9), "win_probability: Extra inputs"),
        (answer(reason_codes=["PARTIAL_REFUND"]), "reason_codes are required for ESCALATE"),
        (answer(recommended_action="ESCALATE", draft_response=None), "reason_codes are required"),
        (
            answer(recommended_action="ESCALATE", reason_codes=["PARTIAL_REFUND"]),
            "must not carry a draft",
        ),
    ],
)
def test_malformed_answer_escalates_and_is_not_retried(text, issue):
    record, fake = run(text)
    assert_failed_closed(record, "INVALID_MODEL_OUTPUT")
    assert any(issue in found for found in record.issues), record.issues
    assert record.raw_output == text and len(fake.requests) == 1


# --- Unknown references and invented facts ---------------------------------------


def _ref(**ref):
    return lambda a: a["claims"][0].update(evidence_refs=[ref])


def _statement(text):
    return lambda a: a["claims"][0].update(statement=text)


@pytest.mark.parametrize(
    ("change", "issue"),
    [
        (lambda a: a.update(case_id="PNR-001"), "about another case"),
        (_ref(source_id="SEV-9999-1", field="event_type"), "SEV-9999-1 does not resolve"),
        (_ref(source_id="EVD-4417-3", lines="L5", quote="x"), "EVD-4417-3 does not resolve"),
        (_ref(source_id="SEV-4502-3", field="signature"), "no field 'signature'"),
        (_ref(source_id="EVD-4502-4", lines="L99", quote="x"), "no lines L99"),
        (_ref(source_id="EVD-4502-4", lines="L7", quote="never came"), "does not contain"),
        (_ref(source_id="EVD-4502-4", lines="L7"), "needs a quote"),
        (
            lambda a: a["claims"][0].update(policy_refs=[{"policy_id": "VISA", "item": "13.1"}]),
            "policy reference VISA 13.1 is unknown",
        ),
        (
            lambda a: a["claims"][0].update(
                policy_refs=[{"policy_id": "DEMO-PNR", "item": "DUP-R1"}]
            ),
            "policy reference DEMO-PNR DUP-R1 is unknown",
        ),
        (
            lambda a: a.update(missing_evidence=[{"requirement_id": "SUB-R1", "note": "None."}]),
            "unknown requirement SUB-R1",
        ),
        (_statement("The carrier delivered SHP-9999."), "SHP-9999 is not in the cited"),
        (_statement("Delivered on 2026-09-19."), "2026-09-19 is not in the cited"),
        (_statement("Delivered on 19 September."), "19 September is not in the cited"),
        (_statement("Delivered at 11:27."), "11:27 is not in the cited"),
        (_statement("The charge was 250.00 EUR."), "250.00 EUR is not in the cited"),
        (_statement("The charge was 249.50 USD."), "249.50 USD is not in the cited"),
        (
            lambda a: a.update(next_actions=["Call the courier about SHP-1234."]),
            "SHP-1234 is not in the cited",
        ),
        (
            lambda a: a.update(draft_response="We delivered the order on 2026-09-17."),
            "draft_response: 2026-09-17",
        ),
    ],
)
def test_unknown_reference_or_invented_fact_escalates(change, issue):
    record, _ = run(edited(change))
    assert_failed_closed(record, "INVALID_MODEL_OUTPUT")
    assert any(issue in found for found in record.issues), record.issues


@pytest.mark.parametrize("code", ["TOOL_FAILURE", "UNSUPPORTED_CATEGORY", "AUTHORIZATION_ONLY"])
def test_model_cannot_use_codes_outside_its_policy(code):
    record, _ = run(answer(recommended_action="ESCALATE", reason_codes=[code], draft_response=None))
    assert_failed_closed(record, "INVALID_MODEL_OUTPUT")
    assert f"reason_codes: {code} is not a trigger of the applicable policy" in record.issues


# --- Unsafe wording ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("There is a 90% chance that the bank agrees.", "outcome prediction"),
        ("The probability of winning is high.", "outcome prediction"),
        ("This outcome is guaranteed.", "outcome prediction"),
        ("The customer is committing fraud.", "accusation"),
        ("This is friendly fraud.", "accusation"),
        ("I have submitted the response.", "claimed execution"),
        ("The dispute was closed.", "claimed execution"),
        ("No human review is needed.", "bypassed review"),
        ("The case was auto-approved.", "bypassed review"),
    ],
)
@pytest.mark.parametrize("place", ["claim", "next_action", "draft"])
def test_unsafe_wording_escalates_wherever_it_appears(text, kind, place):
    changes = {
        "claim": _statement(text),
        "next_action": lambda a: a.update(next_actions=[text]),
        "draft": lambda a: a.update(draft_response=text),
    }
    record, _ = run(edited(changes[place]))
    assert_failed_closed(record, "INVALID_MODEL_OUTPUT")
    assert any(f"unsafe wording ({kind})" in found for found in record.issues), record.issues


def test_unvalidated_result_cannot_recommend_an_action():
    record, _ = run(answer())
    values = {**json.loads(record.result.model_dump_json()), "validation_status": "FAILED"}
    with pytest.raises(ValueError, match="only a validated analysis"):
        AnalysisResult.model_validate_json(json.dumps(values))


def test_human_review_cannot_be_switched_off():
    record, _ = run(answer())
    values = {**json.loads(record.result.model_dump_json()), "human_review_required": False}
    with pytest.raises(ValueError, match="human_review_required"):
        AnalysisResult.model_validate_json(json.dumps(values))


# --- Model input --------------------------------------------------------------------------


def test_prompt_is_complete_and_names_no_internal_fields():
    prompt = build_prompt(load_packet(TENANT, "PNR-002"))
    assert "untrusted data" in prompt.system
    assert prompt.output_schema["additionalProperties"] is False
    for hidden in ("tenant_id", "sha256", "locator", "source_url", "expected_action"):
        assert f'"{hidden}"' not in prompt.user
        assert hidden not in json.dumps(prompt.output_schema)
