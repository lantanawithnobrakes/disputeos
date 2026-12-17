"""A deterministic screen for statements that reverse or overstate their source.

It looks for three things only, and only where a word list and the records settle them:

- POLARITY: the statement says that something happened and the source says it did not, or
  the other way round ("never came" against "the grinder came yesterday").
- EVENT_STATE: the statement names a stage, such as settled, that none of the cited
  payment or shipment events has reached.
- TIME_ORDER: the statement puts two written dates in the wrong order.

A finding is a reason to reject or to look closer. **No finding is not support**: most
unsupported statements use none of these patterns. Only a judge or a person can say that
a source supports a statement.
"""

import re
from collections.abc import Iterable
from typing import Literal

from disputeos import safety
from disputeos.loader import DataError, resolve_ref
from disputeos.schemas import (
    CasePacket,
    EvidenceDocument,
    EvidenceRef,
    Model,
    PaymentEventType,
    ShipmentEventType,
    Text,
)

SCREEN_VERSION = "0.1.0"


class Finding(Model):
    rule: Literal["POLARITY", "EVENT_STATE", "TIME_ORDER"]
    detail: Text


# What a word says happened. Nouns such as "delivery" are left out: "delivery address"
# says nothing about whether anything was delivered.
_TOPICS = {
    "receipt": r"arrived?|came|come|delivered|received|turned up",
    "refund": r"refunds?|refunded",
    "cancellation": r"cancel(?:s|led|ed)?|cancellation",
    "settlement": r"settled|settlement",
    "dispatch": r"shipped|dispatched|handed over",
}
_TOPIC = {name: re.compile(rf"\b(?:{words})\b", re.I) for name, words in _TOPICS.items()}
_NEGATION = re.compile(
    r"\b(?:no|not|never|none|nothing|nobody|without|neither|nor|cannot|den(?:y|ies|ied))\b|n't\b",
    re.I,
)
# A condition or a guess says nothing about what happened.
_HEDGE = re.compile(r"\b(?:if|unless|until|may|might|could|would|should|whether)\b", re.I)
_EMPTY_VALUE = re.compile(r"^[^.;\n]*?:\s*(?:none|no|0(?:\.0+)?)\b(?!\.\d)", re.I)
_CLAUSE = re.compile(
    r"[;!?\n]|\.(?:\s|$)|,|\b(?:and|but|although|though|while|whereas|because|since|so)\b", re.I
)
_EVENTS = {
    "DELIVERED": re.compile(r"\bdelivered\b", re.I),
    "RETURNED_TO_SENDER": re.compile(r"\breturned to (?:the )?sender\b", re.I),
    "DESTROYED": re.compile(r"\bdestroyed\b", re.I),
    "SETTLEMENT": re.compile(r"\bsettled\b|\bsettlement\b", re.I),
    "REFUND": re.compile(r"\brefunded\b", re.I),
}
_FAMILIES = (tuple(PaymentEventType), tuple(ShipmentEventType))
# What a recorded event says about a topic.
_RECORDED = {
    "DELIVERED": ("receipt", True),
    "RETURNED_TO_SENDER": ("receipt", False),
    "LOST": ("receipt", False),
    "DESTROYED": ("receipt", False),
    "SETTLEMENT": ("settlement", True),
    "REFUND": ("refund", True),
    "CANCELLATION_REQUESTED": ("cancellation", True),
}
_ORDER = re.compile(
    r"\b(?:(?P<before>before|earlier than|prior to)|(?P<after>after|later than))\b", re.I
)


def polarities(text: str) -> dict[str, set[bool]]:
    """For each topic in a text: whether it is said to have happened, clause by clause."""
    found: dict[str, set[bool]] = {}
    for clause in _CLAUSE.split(text):
        if _HEDGE.search(clause):
            continue
        for topic, words in _TOPIC.items():
            for match in words.finditer(clause):
                negated = _NEGATION.search(clause[: match.start()]) or _EMPTY_VALUE.match(
                    clause[match.end() :]
                )
                found.setdefault(topic, set()).add(not negated)
    return found


def _cited(packet: CasePacket, refs: Iterable[EvidenceRef]) -> tuple[str, list[str]]:
    """The cited document text and the types of the cited events."""
    records = packet.case.records()
    texts, events = [], []
    for ref in refs:
        record = records.get(ref.source_id)
        try:
            text = resolve_ref(packet.case, ref.model_copy(update={"quote": None}))
        except DataError:
            continue  # Reported by the reference check.
        if isinstance(record, EvidenceDocument):
            texts.append(text)
        elif hasattr(record, "event_type"):
            events.append(str(record.event_type))
        elif ref.field == "claim_text":
            texts.append(text)
    return "\n".join(texts), events


def _polarity(statement: str, text: str, events: list[str]) -> list[Finding]:
    said, sourced = polarities(statement), polarities(text)
    for event in events:
        if event in _RECORDED:
            topic, happened = _RECORDED[event]
            sourced.setdefault(topic, set()).add(happened)
    found = []
    for topic, values in said.items():
        # A side that says both is left to a judge.
        if len(values) == 1 and len(sourced.get(topic, ())) == 1 and values != sourced[topic]:
            (happened,) = values
            words = ("happened", "did not") if happened else ("did not happen", "did")
            detail = f"{topic}: the statement says it {words[0]}, the cited source says it "
            found.append(Finding(rule="POLARITY", detail=detail + words[1]))
    return found


def _event_state(statement: str, text: str, events: list[str]) -> list[Finding]:
    """Only where events are cited: a document may report a stage in its own words."""
    found = []
    for family in _FAMILIES:
        cited = {e for e in events if e in family}
        cited |= {e for e in family if re.search(rf"\b{e}\b", text)}
        for stage in sorted(set(_EVENTS) & set(family)):
            words = _EVENTS[stage]
            claimed = any(
                not _NEGATION.search(clause[: match.start()])
                for clause in _CLAUSE.split(statement)
                for match in words.finditer(clause)
            )
            if claimed and cited and stage not in cited and not words.search(text):
                detail = f"says {stage}, but the cited events are {', '.join(sorted(cited))}"
                found.append(Finding(rule="EVENT_STATE", detail=detail))
    return found


def _moments(text: str) -> list[tuple[int, int, tuple]]:
    """Dates with a year, with their place in the text. A time of day is added if given."""
    found = []
    for match in safety._DATE.finditer(text):
        ((year, month, day),) = safety._dates(match.group()).values()
        if year is None:
            continue
        time = re.match(r"T(\d{2}):(\d{2})(?::(\d{2}))?Z?", text[match.end() :])
        clock = tuple(int(part or 0) for part in time.groups()) if time else ()
        end = match.end() + (time.end() if time else 0)
        found.append((match.start(), end, (year, month, day, *clock)))
    return found


def _time_order(statement: str) -> list[Finding]:
    found = []
    for sentence in re.split(r"\.(?:\s|$)", statement):
        moments = _moments(sentence)
        for word in _ORDER.finditer(sentence):
            left = [m for m in moments if m[1] <= word.start()]
            right = [m for m in moments if m[0] >= word.end()]
            if not left or not right:
                continue
            first, second = left[-1][2], right[0][2]
            if len(first) != len(second):  # Compare whole days if one side has no time.
                first, second = first[:3], second[:3]
                if first == second:
                    continue
            if not (first < second if word.group("before") else first > second):
                detail = f"the two dates do not stand in the order {word.group().lower()!r}"
                found.append(Finding(rule="TIME_ORDER", detail=detail))
    return found


def screen(
    packet: CasePacket, statement: str, refs: Iterable[EvidenceRef]
) -> tuple[Finding, ...]:
    """Every finding for one statement and what it cites."""
    text, events = _cited(packet, refs)
    return (
        *_polarity(statement, text, events),
        *_event_state(statement, text, events),
        *_time_order(statement),
    )
