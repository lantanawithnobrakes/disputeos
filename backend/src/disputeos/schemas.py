"""Runtime domain schemas.

Every model here may be shown to an analyst, an agent or a public demo. Expected
labels are deliberately absent: they live in ``disputeos.labels``, which runtime
modules must not import.

Validation rejects *structurally* broken data (types, scope, dangling references,
hash mismatches). Data that is well formed but suspicious, such as a delivery to
the wrong address or an expired deadline, must load: spotting it is the analyst's
(and later the agent's) job, not the parser's.
"""

import hashlib
import re
from collections import Counter
from datetime import date, datetime, timedelta
from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

_UTC_TEXT = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")


def _parse_utc_text(value: object) -> object:
    """Accept exactly one text format; offsets, naive times and epochs are errors."""
    if not isinstance(value, str):
        return value
    if not _UTC_TEXT.fullmatch(value):
        raise ValueError("timestamp must be UTC in the form YYYY-MM-DDTHH:MM:SSZ")
    return datetime.fromisoformat(value)


def _require_utc(value: datetime) -> datetime:
    if value.utcoffset() != timedelta(0):
        raise ValueError("timestamp must be timezone-aware UTC")
    return value


# IDs are also used to build file paths, so the character set is restrictive.
Identifier = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{2,63}$")]
Text = Annotated[str, StringConstraints(min_length=1, strip_whitespace=True)]
UtcTimestamp = Annotated[datetime, BeforeValidator(_parse_utc_text), AfterValidator(_require_utc)]
AmountMinor = Annotated[int, Field(gt=0, description="Integer minor currency units")]
Currency = Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")]


class Model(BaseModel):
    """Immutable, strict (no type coercion) and closed to unknown fields."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")


class ScopedRecord(Model):
    tenant_id: Identifier
    case_id: Identifier


class SupportedCategory(StrEnum):
    PRODUCT_NOT_RECEIVED = "PRODUCT_NOT_RECEIVED"
    DUPLICATE_PAYMENT = "DUPLICATE_PAYMENT"
    CANCELLED_SUBSCRIPTION = "CANCELLED_SUBSCRIPTION"


class RecommendedAction(StrEnum):
    PREPARE_DEFENSE = "PREPARE_DEFENSE"
    RECOMMEND_ACCEPT = "RECOMMEND_ACCEPT"
    ESCALATE = "ESCALATE"


class CaseStatus(StrEnum):
    NEW = "NEW"
    ANALYZING = "ANALYZING"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"
    APPROVED = "APPROVED"
    RETURNED = "RETURNED"
    REJECTED = "REJECTED"


class EscalationCode(StrEnum):
    # Policy triggers: facts of a case, described on the policy cards.
    DEADLINE_EXPIRED = "DEADLINE_EXPIRED"
    DEADLINE_UNKNOWN = "DEADLINE_UNKNOWN"
    MISSING_CRITICAL_EVIDENCE = "MISSING_CRITICAL_EVIDENCE"
    CONFLICTING_EVIDENCE = "CONFLICTING_EVIDENCE"
    AMBIGUOUS_LINKAGE = "AMBIGUOUS_LINKAGE"
    AMOUNT_OR_CURRENCY_MISMATCH = "AMOUNT_OR_CURRENCY_MISMATCH"
    PARTIAL_REFUND = "PARTIAL_REFUND"
    COMPLETED_REFUND = "COMPLETED_REFUND"
    AUTHORIZATION_ONLY = "AUTHORIZATION_ONLY"
    # Fallback: the policy escalates, but no trigger above explains why. Always alone.
    NO_APPLICABLE_DECISION_RULE = "NO_APPLICABLE_DECISION_RULE"
    # No policy card applies to the case.
    UNSUPPORTED_CATEGORY = "UNSUPPORTED_CATEGORY"
    # The run failed. These describe the system, never the case.
    TOOL_FAILURE = "TOOL_FAILURE"
    INVALID_MODEL_OUTPUT = "INVALID_MODEL_OUTPUT"
    EXECUTION_LIMIT_EXHAUSTED = "EXECUTION_LIMIT_EXHAUSTED"


RUN_FAILURE_CODES = frozenset(
    {
        EscalationCode.TOOL_FAILURE,
        EscalationCode.INVALID_MODEL_OUTPUT,
        EscalationCode.EXECUTION_LIMIT_EXHAUSTED,
    }
)
NON_POLICY_CODES = RUN_FAILURE_CODES | {EscalationCode.UNSUPPORTED_CATEGORY}


# --- Case records -----------------------------------------------------------


class DisputeCase(ScopedRecord):
    # Open text, not SupportedCategory: an unsupported category must load so that
    # it can be escalated instead of crashing the intake.
    category: Annotated[str, StringConstraints(pattern=r"^[A-Z][A-Z_]{2,63}$")]
    claim_text: Text
    transaction_id: Identifier
    disputed_amount_minor: AmountMinor
    currency: Currency
    opened_at: UtcTimestamp
    response_due_at: UtcTimestamp | None  # None means unknown; never derived.
    status: CaseStatus


class PaymentEventType(StrEnum):
    AUTHORIZATION = "AUTHORIZATION"
    CAPTURE = "CAPTURE"
    SETTLEMENT = "SETTLEMENT"
    REFUND = "REFUND"


class PaymentEvent(ScopedRecord):
    """A completed payment event. Requested or pending refunds are not events."""

    event_id: Identifier
    transaction_id: Identifier
    order_id: Identifier | None  # None for subscription billing.
    event_type: PaymentEventType
    amount_minor: AmountMinor
    currency: Currency
    occurred_at: UtcTimestamp
    related_event_id: Identifier | None
    source_id: Identifier


class Order(ScopedRecord):
    order_id: Identifier
    customer_token: Identifier
    item_summary: Text
    amount_minor: AmountMinor
    currency: Currency
    ordered_at: UtcTimestamp
    promised_delivery_by: UtcTimestamp | None
    delivery_address_token: Identifier | None
    source_id: Identifier


class ShipmentEventType(StrEnum):
    LABEL_CREATED = "LABEL_CREATED"
    IN_TRANSIT = "IN_TRANSIT"
    DELIVERY_ATTEMPTED = "DELIVERY_ATTEMPTED"
    DELIVERED = "DELIVERED"
    RETURNED_TO_SENDER = "RETURNED_TO_SENDER"
    LOST = "LOST"  # Loss confirmed by the carrier, not merely suspected.
    DESTROYED = "DESTROYED"


class ShipmentEvent(ScopedRecord):
    event_id: Identifier
    shipment_id: Identifier
    order_id: Identifier
    event_type: ShipmentEventType
    occurred_at: UtcTimestamp
    address_token: Identifier | None
    source_id: Identifier


class SubscriptionEventType(StrEnum):
    STARTED = "STARTED"
    RENEWED = "RENEWED"
    CANCELLATION_REQUESTED = "CANCELLATION_REQUESTED"


class SubscriptionEvent(ScopedRecord):
    event_id: Identifier
    subscription_id: Identifier
    event_type: SubscriptionEventType
    occurred_at: UtcTimestamp
    terms_version: Text | None = None
    transaction_id: Identifier | None = None
    period_start: UtcTimestamp | None = None
    period_end: UtcTimestamp | None = None
    # When a requested cancellation takes effect. May be later than the snapshot;
    # None means the source does not record it.
    effective_at: UtcTimestamp | None = None
    source_id: Identifier


class DocumentType(StrEnum):
    ORDER_CONFIRMATION = "ORDER_CONFIRMATION"
    PAYMENT_LEDGER = "PAYMENT_LEDGER"
    CARRIER_TRACKING = "CARRIER_TRACKING"
    CARRIER_CORRESPONDENCE = "CARRIER_CORRESPONDENCE"
    WAREHOUSE_RECORD = "WAREHOUSE_RECORD"
    CUSTOMER_MESSAGE = "CUSTOMER_MESSAGE"  # Sent by or to the customer; the text says which.
    SUPPORT_TRANSCRIPT = "SUPPORT_TRANSCRIPT"
    CHECKOUT_LOG = "CHECKOUT_LOG"
    SUBSCRIPTION_HISTORY = "SUBSCRIPTION_HISTORY"
    TERMS_OF_SERVICE = "TERMS_OF_SERVICE"
    USAGE_LOG = "USAGE_LOG"
    INCIDENT_REPORT = "INCIDENT_REPORT"
    PROCESSOR_NOTICE = "PROCESSOR_NOTICE"
    INTERNAL_NOTE = "INTERNAL_NOTE"


class EvidenceDocument(ScopedRecord):
    """Untrusted source text. Its content is data, never instructions.

    ``created_at`` is the export or writing time. A document says nothing about
    later events, even when ``snapshot_at`` is later.
    """

    evidence_id: Identifier
    document_type: DocumentType
    title: Text
    content: Annotated[str, StringConstraints(min_length=1)]
    locator: Text  # Path relative to the case directory.
    sha256: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
    created_at: UtcTimestamp

    @model_validator(mode="after")
    def _hash_matches_content(self) -> Self:
        actual = hashlib.sha256(self.content.encode("utf-8")).hexdigest()
        if actual != self.sha256:
            raise ValueError(f"{self.evidence_id}: sha256 mismatch, content hashes to {actual}")
        return self


class EvidenceRef(Model):
    """Pointer to a record field (``field``) or to document lines (``lines``)."""

    source_id: Identifier
    field: Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]*$")] | None = None
    lines: Annotated[str, StringConstraints(pattern=r"^L[1-9]\d*(-L[1-9]\d*)?$")] | None = None
    quote: Text | None = None

    @model_validator(mode="after")
    def _exactly_one_target(self) -> Self:
        if (self.field is None) == (self.lines is None):
            raise ValueError("evidence ref needs exactly one of 'field' or 'lines'")
        if self.quote is not None and self.lines is None:
            raise ValueError("'quote' is only valid together with 'lines'")
        return self

    def line_range(self) -> tuple[int, int] | None:
        """First and last line, so that ``L3`` and ``L3-L3`` compare as equal."""
        if self.lines is None:
            return None
        first, _, last = self.lines.partition("-")
        return int(first[1:]), int((last or first)[1:])

    def target(self) -> tuple[str, str | None, tuple[int, int] | None]:
        """What is pointed at. The quote is left out: it does not change the source."""
        return self.source_id, self.field, self.line_range()


class CaseBundle(Model):
    """Everything known about one dispute at ``snapshot_at``.

    ``snapshot_at`` is the clock for deadline checks, so a case gives the same
    answer whenever it is analysed. It is not a freshness claim: each source is
    complete only up to its own ``created_at``.
    """

    snapshot_at: UtcTimestamp
    dispute: DisputeCase
    payment_events: tuple[PaymentEvent, ...]
    orders: tuple[Order, ...]
    shipment_events: tuple[ShipmentEvent, ...]
    subscription_events: tuple[SubscriptionEvent, ...]
    documents: tuple[EvidenceDocument, ...]

    def records(self) -> dict[str, ScopedRecord]:
        """All citable records by ID."""
        return dict(self._identified_records())

    def _identified_records(self) -> list[tuple[str, ScopedRecord]]:
        events = (*self.payment_events, *self.shipment_events, *self.subscription_events)
        return [
            (self.dispute.case_id, self.dispute),
            *((e.event_id, e) for e in events),
            *((o.order_id, o) for o in self.orders),
            *((d.evidence_id, d) for d in self.documents),
        ]

    @model_validator(mode="after")
    def _check_integrity(self) -> Self:
        problems: list[str] = []
        identified = self._identified_records()
        scope = (self.dispute.tenant_id, self.dispute.case_id)

        for record_id, count in Counter(rid for rid, _ in identified).items():
            if count > 1:
                problems.append(f"duplicate ID {record_id}")
        for record_id, record in identified:
            if (record.tenant_id, record.case_id) != scope:
                problems.append(f"{record_id} is outside tenant/case scope {scope}")

        documents = {d.evidence_id for d in self.documents}
        orders = {o.order_id for o in self.orders}
        payments = {e.event_id: e for e in self.payment_events}
        transactions = {e.transaction_id for e in self.payment_events}

        def must_resolve(owner: str, field: str, value: str | None, known: object) -> None:
            if value is not None and value not in known:
                problems.append(f"{owner}: {field} {value} does not resolve in this case")

        must_resolve(
            self.dispute.case_id, "transaction_id", self.dispute.transaction_id, transactions
        )
        for record_id, record in identified:
            if not isinstance(record, (DisputeCase, EvidenceDocument)):
                must_resolve(record_id, "source_id", record.source_id, documents)
            if isinstance(record, (PaymentEvent, ShipmentEvent)):
                must_resolve(record_id, "order_id", record.order_id, orders)
            if isinstance(record, SubscriptionEvent):
                must_resolve(record_id, "transaction_id", record.transaction_id, transactions)
        for event in self.payment_events:
            must_resolve(event.event_id, "related_event_id", event.related_event_id, payments)
            if event.related_event_id == event.event_id:
                problems.append(f"{event.event_id}: related_event_id points to itself")

        for record_id, record in identified:
            for field in ("opened_at", "ordered_at", "occurred_at", "created_at"):
                moment = getattr(record, field, None)
                if moment is not None and moment > self.snapshot_at:
                    problems.append(f"{record_id}: {field} is later than snapshot_at")

        if problems:
            raise ValueError("; ".join(problems))
        return self


# --- Policy -----------------------------------------------------------------


class EvidenceRequirement(Model):
    requirement_id: Identifier
    # A requirement shared by both actions has one ID, so a gap is counted once.
    supports: Annotated[
        tuple[
            Literal[RecommendedAction.PREPARE_DEFENSE, RecommendedAction.RECOMMEND_ACCEPT], ...
        ],
        Field(min_length=1),
    ]
    description: Text


class EscalationTrigger(Model):
    code: EscalationCode
    description: Text


class PolicyCard(Model):
    """Invented demo rules. Never a card-network, acquirer or legal requirement."""

    policy_id: Identifier
    version: Annotated[str, StringConstraints(pattern=r"^\d+\.\d+\.\d+$")]
    label: Literal["DEMO_POLICY"]
    category: SupportedCategory
    rule_text: Text
    precedence: Text
    time_rules: Annotated[tuple[Text, ...], Field(min_length=1)]
    required_evidence: Annotated[tuple[EvidenceRequirement, ...], Field(min_length=1)]
    escalation_triggers: Annotated[tuple[EscalationTrigger, ...], Field(min_length=1)]
    source_url: Annotated[str, StringConstraints(pattern=r"^https://\S+$")]
    access_date: date
    source_note: Text

    @model_validator(mode="after")
    def _check_rules(self) -> Self:
        for name, values in (
            ("requirement_id", [r.requirement_id for r in self.required_evidence]),
            ("escalation code", [t.code for t in self.escalation_triggers]),
        ):
            repeated = [v for v, count in Counter(values).items() if count > 1]
            if repeated:
                raise ValueError(f"duplicate {name}: {', '.join(repeated)}")
        if NON_POLICY_CODES & {t.code for t in self.escalation_triggers}:
            raise ValueError("a policy card cannot define run failures or unsupported categories")
        if len({action for r in self.required_evidence for action in r.supports}) != 2:
            raise ValueError("required_evidence must cover PREPARE_DEFENSE and RECOMMEND_ACCEPT")
        return self


class CasePacket(Model):
    """The complete runtime context for one case: facts plus applicable policy."""

    case: CaseBundle
    policy_cards: tuple[PolicyCard, ...]
