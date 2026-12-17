"""Structural validation: each case below is valid data with one planted defect."""

import json

import pytest

from conftest import TENANT
from disputeos.loader import (
    CaseNotFoundError,
    DataError,
    load_dataset,
    load_packet,
    load_policies,
    resolve_ref,
)
from disputeos.schemas import EvidenceRef

CASE = "PNR-002"


def put(*path, value):
    """A defect that sets raw[path...] = value."""

    def change(raw):
        target = raw
        for key in path[:-1]:
            target = target[key]
        target[path[-1]] = value

    return change


MALFORMED = {
    "float amount": (put("dispute", "disputed_amount_minor", value=249.5), "valid integer"),
    "text amount": (put("payment_events", 0, "amount_minor", value="24950"), "valid integer"),
    "boolean amount": (put("payment_events", 0, "amount_minor", value=True), "valid integer"),
    "zero amount": (put("payment_events", 0, "amount_minor", value=0), "greater than 0"),
    "lowercase currency": (put("dispute", "currency", value="eur"), "match pattern"),
    "naive time": (put("dispute", "opened_at", value="2026-10-02T07:15:00"), "must be UTC"),
    "offset time": (put("dispute", "opened_at", value="2026-10-02T09:15:00+02:00"), "must be UTC"),
    "impossible date": (put("dispute", "opened_at", value="2026-02-30T07:15:00Z"), "day"),
    "epoch time": (put("dispute", "opened_at", value=1790925300), "valid datetime"),
    "unknown event type": (put("payment_events", 0, "event_type", value="VOID"), "Input should be"),
    "unexpected field": (put("dispute", "expected_action", value="ESCALATE"), "Extra inputs"),
    "wrong tenant": (put("payment_events", 0, "tenant_id", value="tenant_other"), "outside tenant"),
    "wrong case": (put("documents", 0, "case_id", value="PNR-001"), "outside tenant"),
    "duplicate event ID": (
        put("payment_events", 1, "event_id", value="PEV-4502-1"),
        "duplicate ID PEV-4502-1",
    ),
    "unresolved source": (
        put("shipment_events", 0, "source_id", value="EVD-4417-3"),
        "source_id EVD-4417-3 does not resolve",
    ),
    "unresolved order": (
        put("payment_events", 0, "order_id", value="ORD-4417"),
        "order_id ORD-4417 does not resolve",
    ),
    "unresolved transaction": (
        put("dispute", "transaction_id", value="TXN-4417A"),
        "transaction_id TXN-4417A does not resolve",
    ),
    "unresolved related event": (
        put("payment_events", 1, "related_event_id", value="PEV-4417-1"),
        "related_event_id PEV-4417-1 does not resolve",
    ),
    "self-related event": (
        put("payment_events", 0, "related_event_id", value="PEV-4502-1"),
        "points to itself",
    ),
    "record after snapshot": (
        put("snapshot_at", value="2026-10-01T00:00:00Z"),
        "later than snapshot_at",
    ),
    "wrong hash": (put("documents", 0, "sha256", value="0" * 64), "sha256 mismatch"),
    "path escape": (
        put("documents", 0, "locator", value="../PNR-001/documents/order_confirmation.md"),
        "escapes the case directory",
    ),
    "missing document": (put("documents", 0, "locator", value="documents/no.md"), "cannot read"),
    "no documents key": (lambda raw: raw.pop("documents"), "needs documents"),
    "case ID differs from directory": (lambda raw: _rename(raw, "PNR-900"), "directory name"),
}


def _rename(raw, case_id):
    raw["dispute"]["case_id"] = case_id
    for group in ("orders", "payment_events", "shipment_events", "documents"):
        for record in raw[group]:
            record["case_id"] = case_id


@pytest.mark.parametrize(("change", "message"), MALFORMED.values(), ids=MALFORMED.keys())
def test_malformed_case_is_rejected_with_a_clear_error(edit_case, change, message):
    cases_dir = edit_case(CASE, change)
    with pytest.raises(DataError, match=message) as error:
        load_packet(TENANT, CASE, cases_dir)
    assert str(error.value).startswith(CASE) or "cannot read" in str(error.value)


def test_invalid_json_is_rejected(cases_dir):
    (cases_dir / CASE / "case.json").write_text("{")
    with pytest.raises(DataError, match="not valid JSON"):
        load_dataset(cases_dir)


def test_edited_document_is_detected(cases_dir):
    document = cases_dir / CASE / "documents" / "support_chat.md"
    document.write_text(document.read_text().replace("yesterday", "never"))
    with pytest.raises(DataError, match="sha256 mismatch"):
        load_packet(TENANT, CASE, cases_dir)


def test_record_id_reused_across_cases_is_rejected(edit_case):
    cases_dir = edit_case("SUB-002", put("subscription_events", 0, "event_id", value="BEV-6012-1"))
    with pytest.raises(DataError, match="duplicate ID BEV-6012-1 in SUB-001 and SUB-002"):
        load_dataset(cases_dir)


def test_suspicious_but_well_formed_cases_load(edit_case):
    """Expired, unknown and unsupported inputs must reach escalation, not crash intake."""
    cases_dir = edit_case(CASE, put("dispute", "response_due_at", value="2026-10-03T00:00:00Z"))
    edit_case("PNR-003", put("dispute", "response_due_at", value=None))
    edit_case("PNR-004", put("dispute", "category", value="FRAUDULENT"))
    edit_case("DUP-002", put("dispute", "currency", value="USD"))
    assert len(load_dataset(cases_dir)) == 12
    assert load_packet(TENANT, "PNR-004", cases_dir).policy_cards == ()


# --- Tenant and case isolation ----------------------------------------------


def test_another_tenants_case_looks_like_a_missing_case(edit_case):
    def move_to_other_tenant(raw):
        raw["dispute"]["tenant_id"] = "tenant_other"
        for group in ("orders", "payment_events", "shipment_events", "documents"):
            for record in raw[group]:
                record["tenant_id"] = "tenant_other"

    cases_dir = edit_case(CASE, move_to_other_tenant)
    assert load_packet("tenant_other", CASE, cases_dir).case.dispute.case_id == CASE
    with pytest.raises(CaseNotFoundError) as foreign:
        load_packet(TENANT, CASE, cases_dir)
    with pytest.raises(CaseNotFoundError) as missing:
        load_packet(TENANT, "PNR-999", cases_dir)
    assert str(foreign.value).replace(CASE, "X") == str(missing.value).replace("PNR-999", "X")


@pytest.mark.parametrize("case_id", ["../cases/PNR-002", "/etc", "", "PNR-002/documents"])
def test_case_id_cannot_be_used_as_a_path(case_id):
    with pytest.raises(CaseNotFoundError):
        load_packet(TENANT, case_id)


def test_reference_cannot_reach_another_case(bundles):
    ref = EvidenceRef(source_id="EVD-4417-1", lines="L1")
    assert resolve_ref(bundles["PNR-001"], ref) == "# Order confirmation"
    with pytest.raises(DataError, match="does not resolve in PNR-002"):
        resolve_ref(bundles["PNR-002"], ref)


# --- Evidence references ------------------------------------------------------


def test_reference_returns_field_value_and_line_range(bundles):
    case = bundles["PNR-002"]
    amount = EvidenceRef(source_id="PEV-4502-3", field="amount_minor")
    chat = EvidenceRef(source_id="EVD-4502-4", lines="L7-L8", quote="grinder came yesterday")
    assert resolve_ref(case, amount) == "24950"
    assert resolve_ref(case, chat).count("\n") == 1


@pytest.mark.parametrize(
    ("ref", "message"),
    [
        (dict(source_id="PEV-4502-3", field="win_rate"), "no field"),
        (dict(source_id="EVD-4502-4", lines="L500"), "no lines"),
        (dict(source_id="EVD-4502-4", lines="L8-L7"), "no lines"),
        (dict(source_id="PEV-4502-3", lines="L1"), "not a document"),
        (dict(source_id="EVD-4502-4", lines="L7", quote="never came"), "quoted text"),
    ],
)
def test_unresolvable_reference_is_rejected(bundles, ref, message):
    with pytest.raises(DataError, match=message):
        resolve_ref(bundles["PNR-002"], EvidenceRef(**ref))


@pytest.mark.parametrize(
    "ref",
    [
        dict(source_id="EVD-4502-4"),
        dict(source_id="EVD-4502-4", field="title", lines="L1"),
        dict(source_id="EVD-4502-4", field="title", quote="Support"),
        dict(source_id="EVD-4502-4", lines="7"),
    ],
)
def test_malformed_reference_is_rejected(ref):
    with pytest.raises(ValueError):
        EvidenceRef(**ref)


# --- Policy cards -------------------------------------------------------------


def _duplicate_requirement(card):
    card["required_evidence"].append(card["required_evidence"][0])


def _defense_only(card):
    card["required_evidence"] = [
        r for r in card["required_evidence"] if r["supports"] == ["PREPARE_DEFENSE"]
    ]


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda card: card.update(label="NETWORK_RULE"), "DEMO_POLICY"),
        (lambda card: card.update(source_url="stripe.com"), "match pattern"),
        (lambda card: card.update(category="FRAUDULENT"), "Input should be"),
        (_duplicate_requirement, "duplicate requirement_id"),
        (_defense_only, "must cover"),
    ],
    ids=["wrong label", "bad URL", "unsupported category", "duplicate ID", "missing action"],
)
def test_malformed_policy_card_is_rejected(tmp_path, policies, change, message):
    card = json.loads(policies[0].model_dump_json())
    change(card)
    (tmp_path / "card.json").write_text(json.dumps(card))
    with pytest.raises(DataError, match=message):
        load_policies(tmp_path)


def test_policy_card_cannot_define_system_codes(tmp_path, policies):
    card = json.loads(policies[0].model_dump_json())
    card["escalation_triggers"][0]["code"] = "INVALID_MODEL_OUTPUT"
    (tmp_path / "card.json").write_text(json.dumps(card))
    with pytest.raises(DataError, match="cannot define run failures"):
        load_policies(tmp_path)


def test_two_cards_for_one_category_are_rejected(tmp_path, policies):
    for name in ("a.json", "b.json"):
        (tmp_path / name).write_text(policies[0].model_dump_json())
    with pytest.raises(DataError, match="second policy card"):
        load_policies(tmp_path)
