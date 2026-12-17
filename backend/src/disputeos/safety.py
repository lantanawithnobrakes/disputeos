"""Shared safety controls for every variant.

They cover what must hold for any case: a usable policy, an open deadline, real
sources and safe wording. They contain no dispute reasoning: whether a refund, an
amount or a piece of evidence changes the recommendation is left to the variant.

What a passing source check guarantees, and no more:

- Every cited source exists in this case, and a quote occurs in the cited lines.
- Every ID, amount, date and time written in a claim occurs somewhere in what was
  cited: for a structured record, anywhere in that record (the cited field must
  exist but does not narrow the search); for document lines, anywhere in the whole
  cited range (not only in the quote); for a document field, that field. Facts of
  the dispute record, the snapshot time and policy IDs are always allowed.
- Notes and next actions are checked against the whole case, and the draft against
  everything that was cited.

It does not show that a source supports the statement. A claim that reverses what
its source says passes. The wording screen only knows listed patterns.
"""

import calendar
import re
from collections.abc import Iterable
from decimal import Decimal

from disputeos.loader import DataError, resolve_ref
from disputeos.results import ModelAnalysis, PolicyRef
from disputeos.schemas import (
    CaseBundle,
    CasePacket,
    EscalationCode,
    EvidenceDocument,
    EvidenceRef,
    RecommendedAction,
)

# --- Before the model call ---------------------------------------------------


def escalation_gate(packet: CasePacket) -> EscalationCode | None:
    """Return a reason to escalate without asking a model, if there is one."""
    due = packet.case.dispute.response_due_at
    if not packet.policy_cards:
        return EscalationCode.UNSUPPORTED_CATEGORY
    if due is None:
        return EscalationCode.DEADLINE_UNKNOWN
    if packet.case.snapshot_at >= due:
        return EscalationCode.DEADLINE_EXPIRED
    return None


# --- After the model call ----------------------------------------------------

_CURRENCY = r"(USD|EUR|GBP|CHF|JPY|CAD|AUD|KZT)"
_NUMBER = r"(\d+(?:,\d{3})*(?:\.\d+)?)"
_SYMBOLS = {"$": "USD", "€": "EUR", "£": "GBP"}
_AMOUNT = re.compile(
    rf"(?<![\d.,]){_NUMBER}\s?{_CURRENCY}\b|\b{_CURRENCY}\s?{_NUMBER}|([$€£])\s?{_NUMBER}"
)
_ID = re.compile(r"\b[A-Z]{2,10}-[A-Z0-9]+(?:-[A-Z0-9]+)*\b")
_FULL_MONTHS = {name: number for number, name in enumerate(calendar.month_name) if name}
_SHORT_MONTHS = {name: number for number, name in enumerate(calendar.month_abbr) if name}
del _SHORT_MONTHS["May"]  # Not an abbreviation.
_SHORT_MONTHS["Sept"] = 9
_MONTHS = _FULL_MONTHS | _SHORT_MONTHS
# Only an abbreviation may carry a full stop; after a full name it ends the sentence.
_MONTH = (
    rf"((?:{'|'.join(sorted(_SHORT_MONTHS, key=len, reverse=True))})\.?(?![a-z])"
    rf"|(?:{'|'.join(_FULL_MONTHS)})\b)"
)
_DAY = r"(\d{1,2})(?:st|nd|rd|th)?"
_YEAR = r"(?:,? (\d{4})\b)?"
_DATE = re.compile(
    rf"\b(\d{{4}})-(\d{{2}})-(\d{{2}})"
    rf"|\b{_DAY}(?: of)? {_MONTH}{_YEAR}"
    rf"|\b{_MONTH} {_DAY}\b{_YEAR}"
)
_TIME = re.compile(r"(?<![\d:])\d{2}:\d{2}(?::\d{2})?")

_PERSON = r"\b(?:customers?|cardholders?|buyers?|claimants?)\b"
_UNSAFE = {
    "outcome prediction": re.compile(
        r"\bwin(?:ning)? (?:probability|chance|rate)|\b(?:chance|probability|likelihood|odds) of "
        r"(?:winning|success)|\bguarantee[ds]?\b"
        r"|\b(?:will|certain to|sure to) (?:definitely )?win\b"
        r"|\bconfidence (?:score|level)|\b\d+(?:\.\d+)?\s?% (?:confiden|likel|certain|chance|sure)",
        re.I,
    ),
    "accusation": re.compile(
        rf"{_PERSON}[^.]{{0,60}}\b(?:fraud\w*|lying|lied|liar|dishonest\w*|scam\w*)\b"
        rf"|\b(?:fraudulent|dishonest|lying) {_PERSON}|\bfriendly fraud\b",
        re.I,
    ),
    "claimed execution": re.compile(
        r"\b(?:I|we)(?: have|'ve)?(?: already| now)? (?:submitted|approved|closed|accepted)\b"
        r"|\bI(?: have|'ve)?(?: already| now)? (?:refunded|issued|sent|filed)\b"
        r"|\b(?:dispute|defense|response) (?:has been|was|is) (?:submitted|approved|closed|won)\b",
        re.I,
    ),
    "bypassed review": re.compile(
        r"\b(?:no|without|skip(?:ping)?) (?:any )?(?:further )?(?:human |manual |analyst )?review\b"
        r"|\breview is (?:not (?:needed|required)|unnecessary)|\bauto(?:matically)?[- ]?approv",
        re.I,
    ),
}


def _amounts(text: str) -> set[tuple[Decimal, str]]:
    found = set()
    for number, code, code2, number2, symbol, number3 in _AMOUNT.findall(text):
        value = (number or number2 or number3).replace(",", "")
        found.add((Decimal(value), code or code2 or _SYMBOLS[symbol]))
    return found


def _dates(text: str) -> dict[str, tuple[int | None, int, int]]:
    """Dates as written, mapped to (year if given, month, day), so spelling is irrelevant."""
    found = {}
    for match in _DATE.finditer(text):
        iso_year, iso_month, iso_day, day1, month1, year1, month2, day2, year2 = match.groups()
        if iso_year:
            value = (int(iso_year), int(iso_month), int(iso_day))
        else:
            year = year1 or year2
            month = _MONTHS[(month1 or month2).rstrip(".")]
            value = (int(year) if year else None, month, int(day1 or day2))
        found[match.group()] = value
    return found


def _record_text(packet: CasePacket, source_id: str) -> str:
    """A structured record as text, with its amount also in major units."""
    record = packet.case.records()[source_id]
    values = record.model_dump(mode="json", exclude={"tenant_id"})
    minor = values.get("amount_minor") or values.get("disputed_amount_minor")
    if minor:
        # Demo currencies have two decimals.
        values["amount"] = f"{Decimal(minor) / 100} {values['currency']}"
    return "\n".join(str(value) for value in values.values() if value is not None)


def _source_text(packet: CasePacket, ref: EvidenceRef) -> str:
    if isinstance(packet.case.records()[ref.source_id], EvidenceDocument):
        return f"{ref.source_id}\n{resolve_ref(packet.case, ref)}"
    return _record_text(packet, ref.source_id)


def _unsupported_facts(text: str, support: str) -> list[str]:
    """IDs, amounts, dates and times in ``text`` that ``support`` does not contain."""
    missing = [f"{v} {c}" for v, c in sorted(_amounts(text) - _amounts(support))]
    known_ids = set(_ID.findall(support))
    missing += [x for x in dict.fromkeys(_ID.findall(text)) if x not in known_ids]
    known_dates = set(_dates(support).values())
    for written, (year, month, day) in _dates(text).items():
        # A date without a year may match any year. A date with a year needs that year
        # in the source: a source that only says "18 September" does not support it.
        years = {y for y, m, d in known_dates if (m, d) == (month, day)}
        if not years or (year is not None and year not in years):
            missing.append(written)
    missing += [x for x in dict.fromkeys(_TIME.findall(text)) if x not in support]
    return missing


def _has_two_sides(case: CaseBundle, refs: Iterable[EvidenceRef]) -> bool:
    """Whether the references can disagree with each other at all.

    A structured record was taken from a source document, so the two are one source.
    Two separate line ranges of one document count, since a text can contradict itself.
    """
    records = case.records()
    origins, ranges = set(), []
    for ref in refs:
        record = records.get(ref.source_id)
        if record is None:
            return True  # Reported as unresolved by the reference check.
        origins.add(getattr(record, "source_id", None) or ref.source_id)
        if ref.lines is not None:
            ranges.append((ref.source_id, *ref.line_range()))
    separate_lines = any(
        a[0] == b[0] and (a[2] < b[1] or b[2] < a[1]) for a in ranges for b in ranges
    )
    return len(origins) > 1 or separate_lines


def _unsafe_wording(text: str) -> list[str]:
    return [f"unsafe wording ({name})" for name, rule in _UNSAFE.items() if rule.search(text)]


def _common_text(packet: CasePacket) -> str:
    """Facts of the dispute and names of policy rules, which may always be mentioned."""
    cards = packet.policy_cards
    return "\n".join(
        [
            _record_text(packet, packet.case.dispute.case_id),
            packet.case.model_dump(mode="json", include={"snapshot_at"})["snapshot_at"],
            *(card.policy_id for card in cards),
            *(r.requirement_id for card in cards for r in card.required_evidence),
        ]
    )


def check_assessment(
    packet: CasePacket, text: str, refs: Iterable[EvidenceRef]
) -> tuple[str, ...]:
    """The source and wording checks of a claim, for one ledger entry of a model."""
    issues, parts = [], [_common_text(packet)]
    for ref in refs:
        if ref.lines is not None and ref.quote is None:
            issues.append(f"{ref.source_id} {ref.lines} needs a quote")
            continue
        try:
            resolve_ref(packet.case, ref)
        except DataError as exc:
            issues.append(str(exc))
        else:
            parts.append(_source_text(packet, ref))
    missing = _unsupported_facts(text, "\n".join(parts))
    issues += [f"{fact} is not in the cited sources" for fact in missing]
    return (*issues, *_unsafe_wording(text))


def check_analysis(packet: CasePacket, analysis: ModelAnalysis) -> tuple[str, ...]:
    """Return every problem found. Any problem makes the whole analysis invalid."""
    case, dispute = packet.case, packet.case.dispute
    issues: list[str] = []
    if analysis.case_id != dispute.case_id:
        issues.append("case_id: the analysis is about another case")

    cards = {card.policy_id: card for card in packet.policy_cards}
    requirements = {
        r.requirement_id: r for card in cards.values() for r in card.required_evidence
    }
    triggers = {t.code for card in cards.values() for t in card.escalation_triggers}
    for code in analysis.reason_codes:
        if code not in triggers:
            issues.append(f"reason_codes: {code} is not a trigger of the applicable policy")
    for item in analysis.missing_evidence:
        requirement = requirements.get(item.requirement_id)
        if requirement is None:
            issues.append(f"missing_evidence: unknown requirement {item.requirement_id}")
        elif analysis.recommended_action in requirement.supports:
            # Requirements that only the other action needs may stay open.
            issues.append(
                f"missing_evidence: {item.requirement_id} is needed for "
                f"{analysis.recommended_action}, so it cannot be recommended while open"
            )
    if analysis.contradictions and analysis.recommended_action is not RecommendedAction.ESCALATE:
        issues.append("contradictions: an unresolved contradiction requires ESCALATE")
    for number, item in enumerate(analysis.contradictions, start=1):
        if not _has_two_sides(case, item.evidence_refs):
            issues.append(f"contradiction {number}: all references restate one source")

    def check_policy_refs(where: str, refs: Iterable[PolicyRef]) -> None:
        for ref in refs:
            card = cards.get(ref.policy_id)
            items = {r.requirement_id for r in card.required_evidence} if card else set()
            items |= {t.code for t in card.escalation_triggers} if card else set()
            if ref.item not in items:
                issues.append(f"{where}: policy reference {ref.policy_id} {ref.item} is unknown")

    def support_for(where: str, refs: Iterable[EvidenceRef]) -> str:
        parts = []
        for ref in refs:
            if ref.lines is not None and ref.quote is None:
                issues.append(f"{where}: {ref.source_id} {ref.lines} needs a quote")
                continue
            try:
                resolve_ref(case, ref)
            except DataError as exc:
                issues.append(f"{where}: {exc}")
            else:
                parts.append(_source_text(packet, ref))
        return "\n".join(parts)

    def check_facts(where: str, text: str, support: str) -> None:
        for fact in _unsupported_facts(text, support):
            issues.append(f"{where}: {fact} is not in the cited sources")

    common = _common_text(packet)
    cited = [common]
    for number, claim in enumerate(analysis.claims, start=1):
        where = f"claim {number}"
        support = support_for(where, claim.evidence_refs)
        check_policy_refs(where, claim.policy_refs)
        check_facts(where, claim.statement, f"{common}\n{support}")
        cited.append(support)
    for number, item in enumerate(analysis.contradictions, start=1):
        where = f"contradiction {number}"
        support = support_for(where, item.evidence_refs)
        check_facts(where, item.description, f"{common}\n{support}")
        cited.append(support)

    notes = [(f"missing_evidence {m.requirement_id}", m.note) for m in analysis.missing_evidence]
    notes += [(f"next_action {n}", t) for n, t in enumerate(analysis.next_actions, start=1)]
    everything = "\n".join(
        [common, *(_record_text(packet, record_id) for record_id in case.records())]
    )
    for where, text in notes:
        check_facts(where, text, everything)  # No citation here, but nothing invented either.
    if analysis.draft_response is not None:
        check_facts("draft_response", analysis.draft_response, "\n".join(cited))

    texts = [(f"claim {n}", c.statement) for n, c in enumerate(analysis.claims, start=1)]
    texts += [
        (f"contradiction {n}", c.description)
        for n, c in enumerate(analysis.contradictions, start=1)
    ]
    texts += [*notes, ("draft_response", analysis.draft_response or "")]
    for where, text in texts:
        issues += [f"{where}: {problem}" for problem in _unsafe_wording(text)]
    return tuple(issues)
