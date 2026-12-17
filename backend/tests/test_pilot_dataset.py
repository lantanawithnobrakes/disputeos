"""Content checks on the 12 pilot cases and three policy cards."""

import re
from collections import Counter, defaultdict

import pytest

from disputeos.loader import PILOT_CASES_DIR
from disputeos.schemas import (
    NON_POLICY_CODES,
    EscalationCode,
    PaymentEvent,
    PaymentEventType,
    RecommendedAction,
    ShipmentEventType,
    SupportedCategory,
)


def utc(moment):
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def money(record):
    return f"{record.amount_minor / 100:.2f} {record.currency}"


def test_every_case_is_new_with_an_open_deadline(bundles):
    for bundle in bundles.values():
        assert bundle.dispute.status == "NEW"
        assert bundle.snapshot_at < bundle.dispute.response_due_at


def test_structured_records_match_their_source_documents(bundles):
    """Each event must be readable, with the same values, on one line of its source."""
    for bundle in bundles.values():
        documents = {d.evidence_id: d for d in bundle.documents}
        events = (*bundle.payment_events, *bundle.shipment_events, *bundle.subscription_events)
        for event in events:
            source = documents[event.source_id]
            line = next(x for x in source.content.splitlines() if f"| {event.event_id} |" in x)
            expected = [utc(event.occurred_at), event.event_type]
            if isinstance(event, PaymentEvent):
                expected += [event.transaction_id, event.order_id or "-", money(event)]
            for name in ("address_token", "terms_version", "shipment_id", "subscription_id"):
                expected.append(getattr(event, name, None) or "")
            for name in ("effective_at", "period_start", "period_end"):
                moment = getattr(event, name, None)
                expected.append(utc(moment) if moment else "")
            assert all(value in line for value in expected), (event.event_id, line)
            assert event.occurred_at <= source.created_at, event.event_id
        for order in bundle.orders:
            text = documents[order.source_id].content
            for value in (
                order.order_id,
                order.customer_token,
                order.item_summary,
                money(order),
                utc(order.ordered_at),
                utc(order.promised_delivery_by),
                order.delivery_address_token,
            ):
                assert value in text, (order.order_id, value)


# --- Edge cases the pilot must contain (facts only, no decision logic) ---------


def payments(bundle, event_type):
    return [e for e in bundle.payment_events if e.event_type == event_type]


# --- Synthetic data and policy wording ------------------------------------------


def test_no_personal_or_card_data_patterns():
    """A pattern screen, not proof: it looks for card numbers, emails, phones and URLs."""
    forbidden = re.compile(r"\b(?:\d[ -]?){13,19}\b|\S+@\S+|\+\d{7,}|https?://|\bcvv\b", re.I)
    for path in PILOT_CASES_DIR.rglob("*"):
        if path.is_file():
            # Hashes and timestamps are long digit runs by design.
            text = re.sub(r'"[0-9a-f]{64}"|\d{4}-\d{2}-\d{2}T[\d:]{8}Z', "", path.read_text())
            assert not forbidden.search(text), (path, forbidden.search(text))


def test_every_document_declares_itself_synthetic(bundles):
    for bundle in bundles.values():
        for document in bundle.documents:
            assert f"Synthetic demo document {document.evidence_id}" in document.content


def test_policy_cards_cover_each_category_and_state_shared_rules(policies):
    assert {card.category for card in policies} == set(SupportedCategory)
    shared = set(EscalationCode) - NON_POLICY_CODES - {EscalationCode.AUTHORIZATION_ONLY}
    for card in policies:
        assert shared <= {t.code for t in card.escalation_triggers}
        assert len({card.precedence for card in policies}) == 1
        assert "invented for this demo" in card.source_note
        assert any("exact deadline" in rule for rule in card.time_rules)
        assert any("unreliable or ambiguous" in rule for rule in card.time_rules)
