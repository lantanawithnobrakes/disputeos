"""What structured records establish about a case, without a model.

The rules come from the policy cards. A requirement is settled only if structured
records answer it. Payment events are the record of what was charged and returned, so
a missing settlement is a fact. For everything else silence proves nothing: the answer
may stand in a document, so the requirement stays UNEVALUATED for the model.

Amounts are integers in minor units and are only compared within one currency. Times
are UTC datetimes.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from disputeos.ledger import (
    AmbiguityCode,
    AssessmentOrigin,
    AssessmentStatus,
    Ledger,
    LedgerEntry,
    Trigger,
)
from disputeos.schemas import (
    CaseBundle,
    CasePacket,
    DocumentType,
    EscalationCode,
    EvidenceRef,
    Order,
    PaymentEvent,
    PaymentEventType,
    ShipmentEvent,
    ShipmentEventType,
    SubscriptionEvent,
    SubscriptionEventType,
    SupportedCategory,
)

SATISFIED, MISSING, CONTRADICTED, AMBIGUOUS, UNEVALUATED = AssessmentStatus
_NOT_DELIVERED = {
    ShipmentEventType.RETURNED_TO_SENDER,
    ShipmentEventType.LOST,
    ShipmentEventType.DESTROYED,
}


@dataclass(frozen=True)
class Finding:
    status: AssessmentStatus
    explanation: str
    refs: tuple[EvidenceRef, ...] = ()
    ambiguity: AmbiguityCode | None = None


def _ambiguous(
    explanation: str,
    refs: tuple[EvidenceRef, ...],
    code: AmbiguityCode = EscalationCode.CONFLICTING_EVIDENCE,
) -> Finding:
    return Finding(AMBIGUOUS, explanation, refs, code)


def _ref(source_id: str, field: str) -> EvidenceRef:
    return EvidenceRef(source_id=source_id, field=field)


def money(amount_minor: int, currency: str) -> str:
    """Demo currencies have two decimals."""
    return f"{amount_minor // 100}.{amount_minor % 100:02d} {currency}"


def _utc(moment: datetime) -> str:
    return f"{moment:%Y-%m-%dT%H:%M:%SZ}"


# --- Payments ---------------------------------------------------------------


class RefundState(StrEnum):
    NONE = "NONE"
    PARTIAL = "PARTIAL"
    COMPLETED = "COMPLETED"
    INCOMPARABLE = "INCOMPARABLE"  # Another currency, or nothing settled to compare with.


@dataclass(frozen=True)
class Payment:
    """All events of one transaction, oldest first."""

    transaction_id: str
    events: tuple[PaymentEvent, ...]

    def of(self, event_type: PaymentEventType) -> tuple[PaymentEvent, ...]:
        return tuple(e for e in self.events if e.event_type is event_type)

    @property
    def settlements(self) -> tuple[PaymentEvent, ...]:
        return self.of(PaymentEventType.SETTLEMENT)

    @property
    def refunds(self) -> tuple[PaymentEvent, ...]:
        return self.of(PaymentEventType.REFUND)

    @property
    def order_ids(self) -> set[str]:
        return {e.order_id for e in self.events if e.order_id is not None}


def payments(case: CaseBundle) -> dict[str, Payment]:
    ordered = sorted(case.payment_events, key=lambda e: (e.occurred_at, e.event_id))
    ids = dict.fromkeys(e.transaction_id for e in ordered)
    return {i: Payment(i, tuple(e for e in ordered if e.transaction_id == i)) for i in ids}


def out_of_order(payment: Payment) -> tuple[PaymentEvent, PaymentEvent] | None:
    """The first event that happened before the event it is supposed to follow."""
    by_id = {e.event_id: e for e in payment.events}
    for event in payment.events:
        earlier = by_id.get(event.related_event_id)
        if earlier is not None and event.occurred_at < earlier.occurred_at:
            return earlier, event
    return None


def refund_state(payment: Payment) -> RefundState:
    if not payment.refunds:
        return RefundState.NONE
    if len({e.currency for e in (*payment.settlements, *payment.refunds)}) > 1:
        return RefundState.INCOMPARABLE
    if not payment.settlements:
        return RefundState.INCOMPARABLE
    settled = sum(e.amount_minor for e in payment.settlements)
    refunded = sum(e.amount_minor for e in payment.refunds)
    return RefundState.COMPLETED if refunded >= settled else RefundState.PARTIAL


def _settled(payment: Payment) -> Finding:
    """Whether a transaction has exactly one settled charge with a plausible history."""
    name = payment.transaction_id
    if not payment.settlements:
        refs = (_ref(payment.events[-1].event_id, "event_type"),)
        return Finding(MISSING, f"{name} has no SETTLEMENT event.", refs)
    refs = tuple(_ref(e.event_id, "amount_minor") for e in payment.settlements)
    if len(refs) > 1:
        return _ambiguous(f"{name} has {len(refs)} SETTLEMENT events.", refs)
    swapped = out_of_order(payment)
    if swapped is not None:
        refs = tuple(_ref(e.event_id, "occurred_at") for e in swapped)
        text = f"{swapped[1].event_id} is recorded before {swapped[0].event_id}, which it follows."
        return _ambiguous(text, refs)
    charge = payment.settlements[0]
    text = f"{name} settled once for {money(charge.amount_minor, charge.currency)}."
    return Finding(SATISFIED, text, refs)


def _no_refund(case: CaseBundle, checked: Iterable[Payment]) -> Finding:
    checked = tuple(checked)
    refunds = [e for payment in checked for e in payment.refunds]
    if refunds:
        refs = tuple(_ref(e.event_id, "amount_minor") for e in refunds)
        return Finding(CONTRADICTED, f"{len(refunds)} completed refund(s) are recorded.", refs)
    last = max(e.occurred_at for payment in checked for e in payment.events)
    ledgers = [
        d
        for d in case.documents
        if d.document_type is DocumentType.PAYMENT_LEDGER and d.created_at >= last
    ]
    if not ledgers:
        return Finding(UNEVALUATED, "No refund event is recorded, but no ledger export covers it.")
    refs = (_ref(ledgers[-1].evidence_id, "created_at"),)
    return Finding(SATISFIED, "No refund event is recorded up to the ledger export.", refs)


def _payment_triggers(case: CaseBundle, checked: tuple[Payment, ...]) -> list[Trigger]:
    """Amount, currency and refund triggers. ``checked`` are the disputed payments."""
    dispute, found = case.dispute, []

    def add(code: EscalationCode, text: str, refs: Iterable[EvidenceRef]) -> None:
        origin = AssessmentOrigin.DETERMINISTIC
        found.append(
            Trigger(code=code, origin=origin, evidence_refs=tuple(refs), explanation=text)
        )

    mismatch = EscalationCode.AMOUNT_OR_CURRENCY_MISMATCH
    charges = payments(case)[dispute.transaction_id].settlements
    if charges:
        asked = money(dispute.disputed_amount_minor, dispute.currency)
        refs = [_ref(dispute.case_id, "disputed_amount_minor")]
        refs += [_ref(e.event_id, "amount_minor") for e in charges]
        if any(e.currency != dispute.currency for e in charges):
            text = f"The dispute is in {dispute.currency}, the charge settled in another currency."
            add(mismatch, text, refs)
        elif sum(e.amount_minor for e in charges) != dispute.disputed_amount_minor:
            add(mismatch, f"The disputed {asked} differs from the settled amount.", refs)

    for payment in payments(case).values():
        state = refund_state(payment)
        refs = [_ref(e.event_id, "amount_minor") for e in (*payment.settlements, *payment.refunds)]
        name = payment.transaction_id
        if state is RefundState.PARTIAL:
            add(EscalationCode.PARTIAL_REFUND, f"Part of {name} was already refunded.", refs)
        elif state is RefundState.COMPLETED and payment in checked:
            add(EscalationCode.COMPLETED_REFUND, f"{name} was already refunded in full.", refs)
        elif state is RefundState.INCOMPARABLE:
            add(mismatch, f"A refund on {name} cannot be compared with a settled charge.", refs)
    return found


# --- Product not received ---------------------------------------------------


def _delivered(case: CaseBundle, order: Order, events: tuple[ShipmentEvent, ...]) -> Finding:
    """DEMO-PNR R3 and its time rule: delivered strictly before the dispute was opened."""
    failed = {e.shipment_id: e for e in events if e.event_type in _NOT_DELIVERED}
    deliveries = [e for e in events if e.event_type is ShipmentEventType.DELIVERED]
    if not deliveries:
        if failed and set(failed) == {e.shipment_id for e in events}:
            refs = tuple(_ref(e.event_id, "event_type") for e in failed.values())
            text = "The carrier records that the parcel was not delivered."
            return Finding(CONTRADICTED, text, refs)
        return Finding(UNEVALUATED, "The carrier events contain no DELIVERED event.")
    if order.delivery_address_token is None:
        return Finding(UNEVALUATED, "A delivery is recorded, but the order has no address token.")
    for event in deliveries:  # One parcel with both outcomes cannot be settled here.
        if event.shipment_id in failed:
            refs = tuple(
                _ref(e.event_id, "event_type") for e in (event, failed[event.shipment_id])
            )
            text = f"{event.shipment_id} is recorded as delivered and as not delivered."
            return _ambiguous(text, refs)
    agreed = _ref(order.order_id, "delivery_address_token")
    matching = [e for e in deliveries if e.address_token == order.delivery_address_token]
    if not matching:
        event = deliveries[-1]
        refs = (agreed, _ref(event.event_id, "address_token"))
        place = event.address_token or "an address that is not recorded"
        text = f"The order names {order.delivery_address_token}, the delivery was at {place}."
        return _ambiguous(text, refs)
    first = min(matching, key=lambda e: e.occurred_at)
    refs = (agreed, _ref(first.event_id, "occurred_at"))
    when = f"Delivered to {first.address_token} at {_utc(first.occurred_at)}"
    if first.occurred_at < case.dispute.opened_at:
        return Finding(SATISFIED, f"{when}, before the dispute was opened.", refs)
    return Finding(MISSING, f"{when}, not strictly before the dispute was opened.", refs)


def _not_delivered(case: CaseBundle, order: Order, events: tuple[ShipmentEvent, ...]) -> Finding:
    """DEMO-PNR R5 and its time rule: promised date passed and no replacement recorded."""
    failed = [e for e in events if e.event_type in _NOT_DELIVERED]
    arrived = [
        e
        for e in events
        if e.event_type is ShipmentEventType.DELIVERED
        and e.address_token is not None
        and e.address_token == order.delivery_address_token
    ]
    if arrived and not failed:
        text = "The carrier records a delivery to the agreed address."
        return Finding(CONTRADICTED, text, (_ref(arrived[0].event_id, "event_type"),))
    if not failed:
        return Finding(UNEVALUATED, "No carrier event records non-delivery.")
    last, promised = failed[-1], order.promised_delivery_by
    refs = (_ref(last.event_id, "event_type"),)
    if any(e.event_type is ShipmentEventType.DELIVERED for e in events):
        return _ambiguous("The carrier events record non-delivery and a delivery.", refs)
    if {e.shipment_id for e in events} != {e.shipment_id for e in failed}:
        other = next(e for e in events if e.shipment_id not in {f.shipment_id for f in failed})
        refs += (_ref(other.event_id, "shipment_id"),)
        return Finding(CONTRADICTED, "Another shipment for this order is recorded.", refs)
    if promised is None:
        return Finding(UNEVALUATED, "The order records no promised delivery date.", refs)
    refs += (_ref(order.order_id, "promised_delivery_by"),)
    if case.snapshot_at <= promised:
        return Finding(MISSING, "Non-delivery is recorded before the promised date.", refs)
    text = f"{last.event_type} is recorded and the promised date has passed."
    return Finding(SATISFIED, text, refs)


def _assess_not_received(case: CaseBundle) -> tuple[dict[str, Finding], list[Trigger]]:
    payment = payments(case)[case.dispute.transaction_id]
    charge = _settled(payment)
    orders = {o.order_id: o for o in case.orders}
    order = orders[next(iter(payment.order_ids))] if len(payment.order_ids) == 1 else None
    findings = {"PNR-R1": charge, "PNR-R6": _no_refund(case, [payment])}
    if charge.status is SATISFIED:
        if order is not None:
            link = _ref(payment.settlements[0].event_id, "order_id")
            text = f"{charge.explanation} It is linked to {order.order_id}."
            findings["PNR-R1"] = Finding(SATISFIED, text, (*charge.refs, link))
        elif payment.order_ids:
            refs = tuple(_ref(e.event_id, "order_id") for e in payment.events if e.order_id)
            code = EscalationCode.AMBIGUOUS_LINKAGE
            findings["PNR-R1"] = _ambiguous("The payment names several orders.", refs, code)
        else:
            findings["PNR-R1"] = Finding(UNEVALUATED, "The payment events name no order.")
    if order is not None:
        refs = tuple(
            _ref(order.order_id, f) for f in ("delivery_address_token", "promised_delivery_by")
        )
        complete = None not in (order.delivery_address_token, order.promised_delivery_by)
        findings["PNR-R2"] = (
            Finding(SATISFIED, f"{order.order_id} states the address and the promised date.", refs)
            if complete
            else Finding(UNEVALUATED, "The order record lacks the address or the promised date.")
        )
        events = tuple(
            sorted(
                (e for e in case.shipment_events if e.order_id == order.order_id),
                key=lambda e: (e.occurred_at, e.event_id),
            )
        )
        findings["PNR-R3"] = _delivered(case, order, events)
        findings["PNR-R5"] = _not_delivered(case, order, events)
    return findings, _payment_triggers(case, (payment,))


# --- Duplicate payment ------------------------------------------------------


def disputed_pair(case: CaseBundle) -> tuple[Payment, Payment] | None:
    """The disputed payment and the only one it can duplicate, if there is exactly one."""
    known = payments(case)
    disputed = known.pop(case.dispute.transaction_id)
    others = list(known.values())
    if len(others) > 1:
        amount = (disputed.events[0].amount_minor, disputed.events[0].currency)
        others = [p for p in others if (p.events[0].amount_minor, p.events[0].currency) == amount]
    return (others[0], disputed) if len(others) == 1 else None


def _assess_duplicate(case: CaseBundle) -> tuple[dict[str, Finding], list[Trigger]]:
    pair = disputed_pair(case)
    if pair is None:
        return {}, _payment_triggers(case, tuple(payments(case).values()))
    triggers = _payment_triggers(case, pair)
    charges = [_settled(payment) for payment in pair]
    worst = next((c for c in charges if c.status is not SATISFIED), None)
    both = tuple(ref for charge in charges for ref in charge.refs)
    text = " ".join(charge.explanation for charge in charges)
    findings = {
        "DUP-R1": worst or Finding(SATISFIED, text, both),
        "DUP-R7": _no_refund(case, pair),
    }
    for payment in pair:
        held = payment.of(PaymentEventType.AUTHORIZATION)
        if held and not payment.settlements:
            triggers.append(
                Trigger(
                    code=EscalationCode.AUTHORIZATION_ONLY,
                    origin=AssessmentOrigin.DETERMINISTIC,
                    evidence_refs=(_ref(held[0].event_id, "event_type"),),
                    explanation=f"{payment.transaction_id} was authorized but not settled.",
                )
            )
    if all(len(payment.order_ids) == 1 for payment in pair):
        first, second = (next(iter(payment.order_ids)) for payment in pair)
        linked = tuple(
            _ref(next(e for e in p.events if e.order_id).event_id, "order_id") for p in pair
        )
        if first != second:
            text = f"The payments belong to {first} and {second}."
            findings["DUP-R2"] = Finding(SATISFIED, text, linked)
            findings["DUP-R5"] = Finding(CONTRADICTED, text, linked)
            delivered = {
                e.order_id: e
                for e in case.shipment_events
                if e.event_type is ShipmentEventType.DELIVERED
            }
            if {first, second} <= set(delivered):
                refs = tuple(_ref(delivered[o].event_id, "event_type") for o in (first, second))
                text = "The carrier records a delivery for each order."
                findings["DUP-R4"] = Finding(SATISFIED, text, refs)
        else:
            text = f"Both payments belong to {first}."
            findings["DUP-R2"] = Finding(CONTRADICTED, text, linked)
            amounts = [(p.events[-1] if not p.settlements else p.settlements[0]) for p in pair]
            same = len({(e.amount_minor, e.currency) for e in amounts}) == 1
            refs = (*linked, *(_ref(e.event_id, "amount_minor") for e in amounts))
            text += " The amounts are equal." if same else " The amounts differ."
            findings["DUP-R5"] = Finding(SATISFIED if same else CONTRADICTED, text, refs)
    return findings, triggers


# --- Cancelled subscription -------------------------------------------------


def billing_is_permitted(billed_at: datetime, effective_at: datetime) -> bool:
    """Only strictly before the cancellation takes effect."""
    return billed_at < effective_at


def _linked_subscription(case: CaseBundle) -> tuple[SubscriptionEvent | None, str | None]:
    """The disputed renewal, and the subscription if it is certain."""
    disputed = case.dispute.transaction_id
    renewals = [
        e
        for e in case.subscription_events
        if e.event_type is SubscriptionEventType.RENEWED and e.transaction_id == disputed
    ]
    if len(renewals) == 1:
        return renewals[0], renewals[0].subscription_id
    known = {e.subscription_id for e in case.subscription_events}
    return None, next(iter(known)) if len(known) == 1 else None


def _assess_subscription(case: CaseBundle) -> tuple[dict[str, Finding], list[Trigger]]:
    payment = payments(case)[case.dispute.transaction_id]
    renewal, subscription_id = _linked_subscription(case)
    events = [e for e in case.subscription_events if e.subscription_id == subscription_id]
    findings = {"SUB-R6": _no_refund(case, [payment])}

    terms = [
        e for e in events if e.event_type is SubscriptionEventType.STARTED and e.terms_version
    ]
    if len(terms) == 1:
        refs = (_ref(terms[0].event_id, "terms_version"),)
        # The version is free text from a source, so it is cited and not repeated.
        text = "The start record names the accepted terms version."
        findings["SUB-R1"] = Finding(SATISFIED, text, refs)

    charge = _settled(payment)
    if charge.status is not SATISFIED:
        findings["SUB-R3"] = charge
    elif renewal is None:
        findings["SUB-R3"] = Finding(UNEVALUATED, "No renewal record names the disputed payment.")
    elif renewal.period_start is None or renewal.period_end is None:
        findings["SUB-R3"] = Finding(UNEVALUATED, "The renewal record has no billing period.")
    else:
        refs = (*charge.refs, _ref(renewal.event_id, "period_start"))
        text = f"{charge.explanation} {renewal.event_id} records its billing period."
        findings["SUB-R3"] = Finding(SATISFIED, text, refs)

    requests = [e for e in events if e.event_type is SubscriptionEventType.CANCELLATION_REQUESTED]
    times = {e.effective_at for e in requests}
    refs = tuple(_ref(e.event_id, "effective_at") for e in requests)
    if not requests:
        findings["SUB-R2"] = Finding(UNEVALUATED, "The subscription events hold no cancellation.")
    elif times == {None}:
        text = "The cancellation record has no effective time."
        findings["SUB-R2"] = Finding(UNEVALUATED, text, refs)
    elif len(times) > 1:
        text = "The cancellation records state different effective times."
        findings["SUB-R2"] = _ambiguous(text, refs)
    else:
        effective = times.pop()
        text = f"The cancellation took or takes effect at {_utc(effective)}."
        findings["SUB-R2"] = Finding(SATISFIED, text, refs)
        billed = payment.of(PaymentEventType.AUTHORIZATION)
        if len(billed) == 1:
            refs = (_ref(billed[0].event_id, "occurred_at"), refs[0])
            permitted = billing_is_permitted(billed[0].occurred_at, effective)
            order = "before" if permitted else "at or after"
            text = f"Billed at {_utc(billed[0].occurred_at)}, {order} {_utc(effective)}."
            findings["SUB-R4"] = Finding(SATISFIED if permitted else CONTRADICTED, text, refs)
            findings["SUB-R5"] = Finding(CONTRADICTED if permitted else SATISFIED, text, refs)
    return findings, _payment_triggers(case, (payment,))


# --- Ledger -----------------------------------------------------------------

_ASSESSORS: dict[str, Callable[[CaseBundle], tuple[dict[str, Finding], list[Trigger]]]] = {
    SupportedCategory.PRODUCT_NOT_RECEIVED: _assess_not_received,
    SupportedCategory.DUPLICATE_PAYMENT: _assess_duplicate,
    SupportedCategory.CANCELLED_SUBSCRIPTION: _assess_subscription,
}


def assess(packet: CasePacket) -> Ledger:
    """One entry per requirement of the policy card, in its order."""
    (card,) = packet.policy_cards
    findings, triggers = _ASSESSORS[packet.case.dispute.category](packet.case)
    open_question = Finding(UNEVALUATED, "Structured records cannot answer this.")
    entries = []
    for requirement in card.required_evidence:
        finding = findings.get(requirement.requirement_id, open_question)
        entries.append(
            LedgerEntry(
                requirement_id=requirement.requirement_id,
                policy_version=card.version,
                status=finding.status,
                origin=AssessmentOrigin.DETERMINISTIC,
                evidence_refs=finding.refs,
                explanation=finding.explanation,
                ambiguity=finding.ambiguity,
            )
        )
    return Ledger(policy_id=card.policy_id, entries=tuple(entries), triggers=tuple(triggers))
