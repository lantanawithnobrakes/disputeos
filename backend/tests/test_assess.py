"""Deterministic assessments and the policy decision, on cases built in this file.

Nothing here comes from the datasets or their labels: every record and every expected
status was written from the policy cards.
"""

import hashlib
from datetime import UTC, datetime, timedelta

import pytest

from disputeos.assess import RefundState, assess, billing_is_permitted, payments, refund_state
from disputeos.decide import decide
from disputeos.ledger import (
    AssessmentOrigin,
    AssessmentStatus,
    Ledger,
    LedgerEntry,
    PolicyDecision,
    Trigger,
)
from disputeos.loader import load_policies
from disputeos.schemas import (
    CaseBundle,
    CasePacket,
    DisputeCase,
    EscalationCode,
    EvidenceDocument,
    EvidenceRef,
    Order,
    PaymentEvent,
    ShipmentEvent,
    SubscriptionEvent,
)

CARDS = {card.category: card for card in load_policies()}
SCOPE = {"tenant_id": "tenant_x", "case_id": "CASE-X"}
T0 = datetime(2026, 5, 1, 12, 0, 0, tzinfo=UTC)
SECOND = timedelta(seconds=1)
DAY = timedelta(days=1)
OPENED, SNAPSHOT = T0 + 20 * DAY, T0 + 22 * DAY


def pay(event_id, kind, amount=5000, currency="EUR", at=T0, txn="TXN-1", order="ORD-1", after=None):
    return PaymentEvent.model_validate(
        {**SCOPE, "event_id": event_id, "transaction_id": txn, "order_id": order,
         "event_type": kind, "amount_minor": amount, "currency": currency,
         "occurred_at": at, "related_event_id": after, "source_id": "DOC-LEDGER"},
        strict=False,
    )  # fmt: skip


def charge(txn="TXN-1", order="ORD-1", amount=5000, currency="EUR", at=T0):
    n = txn[-1]
    common = {"amount": amount, "currency": currency, "txn": txn, "order": order}
    return [
        pay(f"PAY-{n}A", "AUTHORIZATION", at=at, **common),
        pay(f"PAY-{n}S", "SETTLEMENT", at=at + DAY, after=f"PAY-{n}A", **common),
    ]


def ship(event_id, kind, at=T0 + 5 * DAY, shipment="SHP-1", order="ORD-1", address="ADDR-1"):
    return ShipmentEvent.model_validate(
        {**SCOPE, "event_id": event_id, "shipment_id": shipment, "order_id": order,
         "event_type": kind, "occurred_at": at, "address_token": address,
         "source_id": "DOC-LEDGER"},
        strict=False,
    )  # fmt: skip


def order(order_id="ORD-1", address="ADDR-1", promised=T0 + 7 * DAY):
    return Order(
        **SCOPE, order_id=order_id, customer_token="CUST-1", item_summary="a lamp",
        amount_minor=5000, currency="EUR", ordered_at=T0, promised_delivery_by=promised,
        delivery_address_token=address, source_id="DOC-LEDGER",
    )  # fmt: skip


def sub(event_id, kind, at=T0, **values):
    return SubscriptionEvent.model_validate(
        {**SCOPE, "event_id": event_id, "subscription_id": "SUB-1", "event_type": kind,
         "occurred_at": at, "source_id": "DOC-LEDGER", **values},
        strict=False,
    )  # fmt: skip


def case(category, paid, *, orders=(), shipped=(), subs=(), snapshot=SNAPSHOT, exported=None, **d):
    text = "Ledger export"
    ledger = EvidenceDocument.model_validate(
        {**SCOPE, "evidence_id": "DOC-LEDGER", "document_type": "PAYMENT_LEDGER",
         "title": "Ledger", "content": text, "locator": "documents/ledger.md",
         "sha256": hashlib.sha256(text.encode()).hexdigest(),
         "created_at": exported or snapshot},
        strict=False,
    )  # fmt: skip
    dispute = {
        **SCOPE, "category": category, "claim_text": "A claim.", "transaction_id": "TXN-1",
        "disputed_amount_minor": 5000, "currency": "EUR", "opened_at": OPENED,
        "response_due_at": SNAPSHOT + 5 * DAY, "status": "NEW", **d,
    }  # fmt: skip
    bundle = CaseBundle(
        snapshot_at=snapshot,
        dispute=DisputeCase.model_validate(dispute, strict=False),
        payment_events=tuple(paid),
        orders=tuple(orders),
        shipment_events=tuple(shipped),
        subscription_events=tuple(subs),
        documents=(ledger,),
    )
    return CasePacket(case=bundle, policy_cards=(CARDS[category],))


def pnr(*shipped, paid=None, agreed=None, **options):
    orders = [agreed or order()]
    paid = charge() if paid is None else paid
    return assess(case("PRODUCT_NOT_RECEIVED", paid, orders=orders, shipped=shipped, **options))


def dup(*paid, orders=("ORD-1",), shipped=(), **options):
    orders = [order(o) for o in orders]
    return assess(case("DUPLICATE_PAYMENT", paid, orders=orders, shipped=shipped, **options))


def subscription(*subs, at=T0, **options):
    paid = charge(order=None, at=at)
    return assess(case("CANCELLED_SUBSCRIPTION", paid, subs=subs, **options))


def statuses(ledger):
    return {e.requirement_id[-2:]: e.status.value for e in ledger.entries}


def codes(ledger):
    return {trigger.code.value for trigger in ledger.triggers}


# --- Money ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("refunds", "state", "code"),
    [
        ([], RefundState.NONE, None),
        ([1], RefundState.PARTIAL, "PARTIAL_REFUND"),
        ([4999], RefundState.PARTIAL, "PARTIAL_REFUND"),
        ([2500, 2499], RefundState.PARTIAL, "PARTIAL_REFUND"),
        ([2500, 2500], RefundState.COMPLETED, "COMPLETED_REFUND"),
        ([5000], RefundState.COMPLETED, "COMPLETED_REFUND"),
    ],
)
def test_refunds_add_up_in_minor_units(refunds, state, code):
    rows = [pay(f"REF-{n}", "REFUND", a, at=T0 + 3 * DAY) for n, a in enumerate(refunds)]
    ledger = pnr(paid=[*charge(), *rows])
    packet = case("PRODUCT_NOT_RECEIVED", [*charge(), *rows], orders=[order()])
    assert refund_state(payments(packet.case)["TXN-1"]) is state
    assert codes(ledger) == ({code} if code else set())
    assert statuses(ledger)["R6"] == ("CONTRADICTED" if refunds else "SATISFIED")


def test_refund_in_another_currency_is_not_added_up():
    ledger = pnr(paid=[*charge(), pay("REF-1", "REFUND", 5000, "USD", T0 + 3 * DAY)])
    assert codes(ledger) == {"AMOUNT_OR_CURRENCY_MISMATCH"}


@pytest.mark.parametrize(
    ("disputed", "currency", "mismatch"),
    [(5000, "EUR", False), (4999, "EUR", True), (5001, "EUR", True), (5000, "USD", True)],
)
def test_disputed_amount_is_compared_exactly_and_within_one_currency(disputed, currency, mismatch):
    ledger = pnr(disputed_amount_minor=disputed, currency=currency)
    assert codes(ledger) == ({"AMOUNT_OR_CURRENCY_MISMATCH"} if mismatch else set())


def test_absent_refund_needs_a_ledger_that_covers_the_payment():
    assert statuses(pnr(exported=T0))["R6"] == "UNEVALUATED"


# --- Payment history --------------------------------------------------------------------


def test_authorization_and_capture_are_not_a_settled_charge():
    held = [pay("PAY-1", "AUTHORIZATION"), pay("PAY-2", "CAPTURE", at=T0 + SECOND)]
    assert statuses(pnr(paid=held))["R1"] == "MISSING"


def test_two_settlements_of_one_transaction_stay_open():
    ledger = pnr(paid=[*charge(), pay("PAY-X", "SETTLEMENT", at=T0 + 2 * DAY)])
    assert ledger.entry("PNR-R1").ambiguity == "CONFLICTING_EVIDENCE"


@pytest.mark.parametrize(("shift", "status"), [(0 * DAY, "SATISFIED"), (-SECOND, "AMBIGUOUS")])
def test_settlement_may_not_precede_the_event_it_follows(shift, status):
    paid = [pay("PAY-1", "AUTHORIZATION"), pay("PAY-2", "SETTLEMENT", at=T0 + shift, after="PAY-1")]
    assert statuses(pnr(paid=paid))["R1"] == status


def test_payment_without_an_order_is_an_open_question_not_a_gap():
    paid = charge(order=None)
    assert statuses(pnr(paid=paid)) | {"R6": ""} == dict.fromkeys(
        ("R1", "R2", "R3", "R4", "R5"), "UNEVALUATED"
    ) | {"R6": ""}


# --- Product not received ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("at", "status"),
    [(OPENED - SECOND, "SATISFIED"), (OPENED, "MISSING"), (OPENED + SECOND, "MISSING")],
)
def test_delivery_counts_only_strictly_before_the_dispute(at, status):
    found = statuses(pnr(ship("SHE-1", "DELIVERED", at)))
    assert (found["R3"], found["R5"]) == (status, "CONTRADICTED")


@pytest.mark.parametrize(
    ("promised", "status"),
    [(SNAPSHOT - SECOND, "SATISFIED"), (SNAPSHOT, "MISSING"), (SNAPSHOT + SECOND, "MISSING")],
)
def test_acceptance_needs_the_promised_date_to_be_over(promised, status):
    returned = ship("SHE-1", "RETURNED_TO_SENDER")
    assert statuses(pnr(returned, agreed=order(promised=promised)))["R5"] == status


def test_silent_carrier_leaves_both_sides_open():
    """No scan and no shipment record are not proof that evidence is missing."""
    for shipped in ([], [ship("SHE-1", "IN_TRANSIT")]):
        found = statuses(pnr(*shipped))
        assert found["R3"] == found["R4"] == found["R5"] == "UNEVALUATED"


@pytest.mark.parametrize("address", ["ADDR-2", None])
def test_delivery_elsewhere_is_ambiguous_and_names_both_records(address):
    entry = pnr(ship("SHE-1", "DELIVERED", address=address)).entry("PNR-R3")
    assert (entry.status, entry.ambiguity) == ("AMBIGUOUS", "CONFLICTING_EVIDENCE")
    assert {ref.source_id for ref in entry.evidence_refs} == {"ORD-1", "SHE-1"}


def test_one_parcel_cannot_be_delivered_and_lost():
    found = statuses(pnr(ship("SHE-1", "DELIVERED"), ship("SHE-2", "LOST", T0 + 6 * DAY)))
    assert found["R3"] == found["R5"] == "AMBIGUOUS"


def test_replacement_shipment_rules_out_acceptance():
    lost, again = ship("SHE-1", "LOST"), ship("SHE-2", "IN_TRANSIT", shipment="SHP-2")
    assert statuses(pnr(lost, again))["R5"] == "CONTRADICTED"


# --- Duplicate payment ------------------------------------------------------------------


def test_two_charges_on_one_order_do_not_prove_a_duplicate():
    ledger = dup(*charge(), *charge("TXN-2"))
    found = statuses(ledger)
    assert (found["R1"], found["R2"], found["R5"]) == ("SATISFIED", "CONTRADICTED", "SATISFIED")
    assert found["R6"] == "UNEVALUATED"  # However close together the charges are.


def test_two_orders_rule_out_acceptance():
    found = statuses(dup(*charge(), *charge("TXN-2", "ORD-2"), orders=("ORD-1", "ORD-2")))
    assert (found["R2"], found["R5"], found["R3"]) == ("SATISFIED", "CONTRADICTED", "UNEVALUATED")


@pytest.mark.parametrize("other", [{"amount": 4999}, {"currency": "USD"}])
def test_different_amounts_on_one_order_are_not_the_same_charge(other):
    assert statuses(dup(*charge(), *charge("TXN-2", **other)))["R5"] == "CONTRADICTED"


def test_authorization_without_settlement_is_reported():
    ledger = dup(*charge(), pay("PAY-9", "AUTHORIZATION", txn="TXN-2"))
    assert codes(ledger) == {"AUTHORIZATION_ONLY"} and statuses(ledger)["R1"] == "MISSING"


def test_refund_on_the_other_payment_counts():
    refund = pay("REF-1", "REFUND", 5000, at=T0 + 3 * DAY, txn="TXN-2")
    assert codes(dup(*charge(), *charge("TXN-2"), refund)) == {"COMPLETED_REFUND"}


def test_unclear_pair_is_left_to_the_documents():
    ledger = dup(*charge(), *charge("TXN-2"), *charge("TXN-3"))
    assert set(statuses(ledger).values()) == {"UNEVALUATED"}


# --- Cancelled subscription -------------------------------------------------------------

STARTED = sub("SBE-1", "STARTED", terms_version="v1")
RENEWED = sub("SBE-3", "RENEWED", transaction_id="TXN-1", period_start=T0, period_end=T0 + 30 * DAY)


def cancelled(effective, event_id="SBE-2"):
    return sub(event_id, "CANCELLATION_REQUESTED", T0 - 3 * DAY, effective_at=effective)


@pytest.mark.parametrize(
    ("effective", "defend", "accept"),
    [
        (T0 + SECOND, "SATISFIED", "CONTRADICTED"),
        (T0, "CONTRADICTED", "SATISFIED"),
        (T0 - SECOND, "CONTRADICTED", "SATISFIED"),
    ],
)
def test_billing_is_compared_with_the_effective_time(effective, defend, accept):
    found = statuses(subscription(STARTED, cancelled(effective), RENEWED))
    assert (found["R4"], found["R5"]) == (defend, accept)
    assert billing_is_permitted(T0, effective) is (defend == "SATISFIED")


def test_request_time_never_replaces_the_effective_time():
    found = statuses(subscription(STARTED, cancelled(None), RENEWED))
    assert found["R2"] == found["R4"] == found["R5"] == "UNEVALUATED"


def test_different_effective_times_stay_open():
    ledger = subscription(STARTED, cancelled(T0), cancelled(T0 + DAY, "SBE-4"), RENEWED)
    assert statuses(ledger)["R2"] == "AMBIGUOUS" and statuses(ledger)["R4"] == "UNEVALUATED"


def test_renewal_of_another_payment_is_not_linked():
    found = statuses(subscription(STARTED, cancelled(T0)))
    assert found["R3"] == "UNEVALUATED"


# --- Decision ---------------------------------------------------------------------------

PNR = CARDS["PRODUCT_NOT_RECEIVED"]
REF = (EvidenceRef(source_id="CASE-X", field="claim_text"),)


def ledger_of(**states):
    """A ledger of DEMO-PNR; requirements that are not named are SATISFIED."""
    entries = []
    for requirement in PNR.required_evidence:
        rid = requirement.requirement_id
        status = AssessmentStatus(states.get(rid[-2:], "SATISFIED"))
        entries.append(
            LedgerEntry(
                requirement_id=rid,
                policy_version=PNR.version,
                status=status,
                origin=AssessmentOrigin.DETERMINISTIC,
                evidence_refs=REF,
                explanation="Test.",
                ambiguity=EscalationCode.CONFLICTING_EVIDENCE if status == "AMBIGUOUS" else None,
            )
        )
    return Ledger(policy_id=PNR.policy_id, entries=tuple(entries), triggers=())


def by_model(ledger, requirement_id, status, ambiguity=None):
    before = ledger.entry(requirement_id)
    return ledger.with_entry(
        LedgerEntry(
            requirement_id=requirement_id,
            policy_version=before.policy_version,
            status=AssessmentStatus(status),
            origin=AssessmentOrigin.LLM,
            evidence_refs=REF,
            explanation="Test.",
            ambiguity=ambiguity,
            replaces=before,
        )
    )


def verdict(ledger, *reported):
    result = decide(PNR, ledger, ledger, tuple(reported))
    if not isinstance(result, PolicyDecision):
        return result
    return result.action.value, [c.value for c in result.codes], list(result.missing)


NO_RULE = ["NO_APPLICABLE_DECISION_RULE"]


@pytest.mark.parametrize(
    ("states", "expected"),
    [
        ({"R5": "CONTRADICTED"}, ("PREPARE_DEFENSE", [], [])),
        ({"R5": "MISSING"}, ("PREPARE_DEFENSE", [], [])),
        ({"R3": "CONTRADICTED"}, ("RECOMMEND_ACCEPT", [], [])),
        ({}, ("ESCALATE", NO_RULE, [])),  # Both sets are met.
        ({"R3": "CONTRADICTED", "R5": "CONTRADICTED"}, ("ESCALATE", NO_RULE, [])),
        (
            {"R4": "MISSING", "R5": "CONTRADICTED"},
            ("ESCALATE", ["MISSING_CRITICAL_EVIDENCE"], ["PNR-R4"]),
        ),
        # The gap in R4 does not matter: a defense is ruled out, whatever R4 turns out to be.
        ({"R3": "CONTRADICTED", "R4": "MISSING"}, ("RECOMMEND_ACCEPT", [], [])),
        (
            {"R3": "AMBIGUOUS", "R5": "CONTRADICTED"},
            ("ESCALATE", ["CONFLICTING_EVIDENCE"], []),
        ),
        # The gap in R4 would remain however the conflict about R3 were settled.
        (
            {"R3": "AMBIGUOUS", "R4": "MISSING", "R5": "CONTRADICTED"},
            ("ESCALATE", ["CONFLICTING_EVIDENCE", "MISSING_CRITICAL_EVIDENCE"], ["PNR-R4"]),
        ),
        ({"R4": "UNEVALUATED", "R5": "CONTRADICTED"}, ("PNR-R4",)),  # Undecided, not missing.
    ],
)
def test_policy_precedence(states, expected):
    assert verdict(ledger_of(**states)) == expected


def test_a_trigger_comes_before_a_complete_requirement_set():
    trigger = Trigger(
        code=EscalationCode.AMBIGUOUS_LINKAGE,
        origin=AssessmentOrigin.LLM,
        evidence_refs=(),
        explanation="Test.",
    )
    found = verdict(ledger_of(R5="CONTRADICTED"), trigger)
    assert found == ("ESCALATE", ["AMBIGUOUS_LINKAGE"], [])


def test_unassessed_requirement_stays_visible_beside_a_trigger():
    ledger = ledger_of(R3="AMBIGUOUS", R4="UNEVALUATED", R5="CONTRADICTED")
    decision = decide(PNR, ledger, ledger)
    assert (decision.codes, decision.unresolved) == (("CONFLICTING_EVIDENCE",), ("PNR-R4",))


@pytest.mark.parametrize("status", ["AMBIGUOUS", "MISSING"])
def test_disputing_a_settled_fact_always_escalates(status):
    """Both sets are met, so dropping one requirement would otherwise decide the case."""
    code = EscalationCode.CONFLICTING_EVIDENCE if status == "AMBIGUOUS" else None
    ledger = by_model(ledger_of(), "PNR-R3", status, code)
    assert verdict(ledger)[0] == "ESCALATE" and verdict(ledger)[1] != NO_RULE


@pytest.mark.parametrize(
    ("before", "after"),
    [("SATISFIED", "CONTRADICTED"), ("CONTRADICTED", "SATISFIED"), ("MISSING", "SATISFIED")],
)
def test_a_settled_fact_cannot_be_replaced(before, after):
    with pytest.raises(ValueError, match="disputed, but not replaced"):
        by_model(ledger_of(R3=before), "PNR-R3", after)


def test_entries_need_sources_and_unevaluated_is_never_an_answer():
    entry = ledger_of().entry("PNR-R1").model_dump()
    for change, message in (
        ({"evidence_refs": ()}, "needs an evidence reference"),
        ({"evidence_refs": REF * 2}, "same source twice"),
        ({"status": AssessmentStatus.AMBIGUOUS}, "needs its escalation code"),
        ({"origin": AssessmentOrigin.LLM}, "keeps the entry it follows"),
    ):
        with pytest.raises(ValueError, match=message):
            LedgerEntry(**{**entry, **change})
    with pytest.raises(ValueError, match="must be an assessment"):
        by_model(ledger_of(R4="UNEVALUATED"), "PNR-R4", "UNEVALUATED")


def test_decision_origin_tells_records_from_model_assessments():
    open_, settled = ledger_of(R4="UNEVALUATED", R5="CONTRADICTED"), ledger_of(R5="CONTRADICTED")
    assert decide(PNR, settled, settled).origin == "DETERMINISTIC"
    assert decide(PNR, open_, by_model(open_, "PNR-R4", "SATISFIED")).origin == "HYBRID"
