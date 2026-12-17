"""Regression tests for the corrections requested at the Phase 1B.1 review."""

import json

import pytest

from conftest import TENANT
from disputeos.labels import check_labels, load_dataset_labels
from disputeos.loader import DataError, load_dataset, load_packet, load_policies
from disputeos.results import ModelAnalysis
from disputeos.safety import _unsupported_facts, check_analysis
from test_variant_a import VALID

PACKET = load_packet(TENANT, "PNR-002")

DELIVERY = {"source_id": "SEV-4502-3", "field": "event_type"}
CHAT = {"source_id": "EVD-4502-4", "lines": "L7", "quote": "the grinder came yesterday"}
ORDER = {"source_id": "ORD-4502", "field": "delivery_address_token"}


def problems(**changes):
    analysis = ModelAnalysis.model_validate_json(json.dumps({**VALID, **changes}))
    return check_analysis(PACKET, analysis)


def one_claim(statement, *refs):
    """Problems of an answer with just this claim; no draft, which needs its own sources."""
    return problems(claims=[claim(statement, *refs)], draft_response=None)


def claim(statement, *refs):
    return {"statement": statement, "evidence_refs": list(refs), "policy_refs": []}


def escalate(**changes):
    values = {"recommended_action": "ESCALATE", "draft_response": None}
    return {**values, "reason_codes": ["CONFLICTING_EVIDENCE"], **changes}


def missing(requirement_id):
    return [{"requirement_id": requirement_id, "note": "No qualifying record."}]


def conflict(*refs):
    return [{"description": "The records disagree.", "evidence_refs": list(refs)}]


# --- A recommendation cannot leave what it needs open ------------------------------


@pytest.mark.parametrize(
    ("action", "requirement_id"),
    [
        ("PREPARE_DEFENSE", "PNR-R1"),
        ("PREPARE_DEFENSE", "PNR-R2"),
        ("PREPARE_DEFENSE", "PNR-R4"),
        ("RECOMMEND_ACCEPT", "PNR-R2"),
        ("RECOMMEND_ACCEPT", "PNR-R5"),
    ],
)
def test_requirement_needed_by_the_action_cannot_be_missing(action, requirement_id):
    found = problems(recommended_action=action, missing_evidence=missing(requirement_id))
    assert any(f"{requirement_id} is needed for {action}" in issue for issue in found), found


@pytest.mark.parametrize(
    ("action", "requirement_id"),
    [("PREPARE_DEFENSE", "PNR-R5"), ("RECOMMEND_ACCEPT", "PNR-R4")],
)
def test_requirement_of_the_other_action_may_be_missing(action, requirement_id):
    assert problems(recommended_action=action, missing_evidence=missing(requirement_id)) == ()


def test_escalation_may_list_any_missing_requirement():
    codes = ["MISSING_CRITICAL_EVIDENCE"]
    assert problems(**escalate(reason_codes=codes, missing_evidence=missing("PNR-R2"))) == ()


@pytest.mark.parametrize("action", ["PREPARE_DEFENSE", "RECOMMEND_ACCEPT"])
def test_recommendation_cannot_acknowledge_an_open_contradiction(action):
    found = problems(recommended_action=action, contradictions=conflict(DELIVERY, CHAT))
    assert "contradictions: an unresolved contradiction requires ESCALATE" in found


def test_escalation_may_report_a_contradiction():
    assert problems(**escalate(contradictions=conflict(DELIVERY, CHAT))) == ()


# --- Evidence references must be distinct -------------------------------------------


@pytest.mark.parametrize(
    ("first", "second"),
    [
        (DELIVERY, DELIVERY),
        (CHAT, CHAT),
        (CHAT, {**CHAT, "lines": "L7-L7"}),
        (CHAT, {**CHAT, "quote": "the grinder"}),
    ],
)
def test_contradiction_cannot_repeat_a_reference(first, second):
    with pytest.raises(ValueError, match="duplicate entry in evidence_refs"):
        problems(**escalate(contradictions=conflict(first, second)))


@pytest.mark.parametrize(
    "refs",
    [
        # A record and the document it was taken from say the same thing by construction.
        (DELIVERY, {"source_id": "EVD-4502-3", "lines": "L9", "quote": "DELIVERED"}),
        (DELIVERY, {"source_id": "SEV-4502-3", "field": "occurred_at"}),
        (DELIVERY, {"source_id": "SEV-4502-2", "field": "event_type"}),  # Same tracking file.
        (
            {"source_id": "EVD-4502-4", "lines": "L7-L8", "quote": "Customer"},
            {"source_id": "EVD-4502-4", "lines": "L8-L9", "quote": "Agent"},
        ),
    ],
)
def test_contradiction_needs_two_sides(refs):
    found = problems(**escalate(contradictions=conflict(*refs)))
    assert "contradiction 1: all references restate one source" in found


@pytest.mark.parametrize(
    "refs",
    [
        (DELIVERY, ORDER),
        (CHAT, {"source_id": "EVD-4502-4", "lines": "L9", "quote": "Works now"}),
    ],
)
def test_two_sources_or_two_passages_can_contradict(refs):
    assert problems(**escalate(contradictions=conflict(*refs))) == ()


def test_claim_cannot_count_one_reference_twice():
    with pytest.raises(ValueError, match="duplicate entry in evidence_refs"):
        problems(claims=[claim("The parcel was delivered.", DELIVERY, DELIVERY)])


def test_claim_may_quote_two_passages_of_the_same_lines():
    second = {**CHAT, "quote": "How do I set it"}
    assert one_claim("The customer asked about the grinder.", CHAT, second) == ()


# --- Dates: spelling is free, the year is not ---------------------------------------


@pytest.mark.parametrize(
    "written",
    [
        "2026-09-18",
        "18 September",
        "September 18",
        "18 September 2026",
        "September 18, 2026",
        "18 Sep 2026",
        "Sept. 18 2026",
        "18th of September 2026",
    ],
)
def test_date_spellings_are_normalised(written):
    assert _unsupported_facts(f"Delivered on {written}.", "2026-09-18T11:26:44Z") == []


@pytest.mark.parametrize(
    "written",
    ["2031-09-18", "18 September 2031", "September 18, 2031", "18 Sep 2031", "18th Sept 2031"],
)
@pytest.mark.parametrize("source", ["2026-09-18T11:26:44Z", "Delivered on 18 September."])
def test_year_must_be_in_the_source(written, source):
    assert _unsupported_facts(f"Delivered on {written}.", source)


def test_source_without_a_year_supports_only_a_date_without_one():
    source = "The parcel came on 18 September."
    assert _unsupported_facts("It came on September 18.", source) == []
    assert _unsupported_facts("It came on 2026-09-18.", source) == ["2026-09-18"]


def test_wrong_year_is_caught_in_a_full_answer():
    found = one_claim("Delivered on 18 September 2031.", DELIVERY)
    assert found == ("claim 1: 18 September 2031 is not in the cited sources",)


# --- What the source check does and does not guarantee -------------------------------


def test_record_reference_supports_any_value_of_that_record():
    """Record level: the cited field must exist, but does not narrow the search."""
    assert one_claim("The parcel went to ADDR-B14.", DELIVERY) == ()


def test_line_reference_supports_the_whole_range_not_only_the_quote():
    wide = {"source_id": "EVD-4502-4", "lines": "L7-L8", "quote": "Agent"}
    assert one_claim("The chat started at 12:04.", wide) == ()
    narrow = {"source_id": "EVD-4502-4", "lines": "L8", "quote": "Agent"}
    assert one_claim("The chat started at 12:04.", narrow) == (
        "claim 1: 12:04 is not in the cited sources",
    )


@pytest.mark.xfail(strict=True, reason="Semantic entailment is a Phase 3 evaluation requirement")
def test_statement_that_reverses_its_source_is_rejected():
    assert one_claim("The customer wrote that the grinder never came.", CHAT)
