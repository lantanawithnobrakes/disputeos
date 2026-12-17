"""Deterministic scores for the path an agent run took. Variant A has no path to score."""

import json

from pydantic import ValidationError

from disputeos.assess import assess
from disputeos.ledger import AssessmentOrigin, Ledger, LedgerEntry
from disputeos.loader import DataError, resolve_ref
from disputeos.results import DecisionSource, Termination
from disputeos.schemas import CasePacket
from disputeos.tools import TOOLS, ToolError
from disputeos.trace import AssessmentSpan, ToolCallSpan
from disputeos.variant_c import AssessmentArguments
from disputeos_eval.decision import Subject, with_sources
from disputeos_eval.metrics import METRICS, Score, measured, not_applicable, not_available

_ARGUMENTS = {name: tool.arguments for name, tool in TOOLS.items()}
_ARGUMENTS["record_assessment"] = AssessmentArguments
_SCOPE_ARGUMENTS = {"tenant_id", "case_id", "path", "file"}
_STEP_LIMITS = {
    Termination.TURN_LIMIT,
    Termination.TOOL_CALL_LIMIT,
    Termination.BUDGET_EXHAUSTED,
    Termination.TIME_LIMIT,
}
_ANSWERED = {Termination.FINAL_ANSWER, Termination.INVALID_ANSWER, Termination.MODEL_REFUSED}
METRIC_IDS = tuple(m.metric_id for m in METRICS.values() if m.group == "trajectory")


def fits_schema(call: ToolCallSpan) -> bool | None:
    """Whether the arguments fit the tool's schema. None if the trace cut them off.

    The runtime reports malformed arguments and a ledger rule's refusal with one error,
    so the arguments are checked again here.
    """
    if call.error is ToolError.UNKNOWN_TOOL:
        return False
    if call.error is not ToolError.INVALID_ARGUMENTS:
        return True  # A repeat is only recognised once its arguments were read before.
    if call.arguments.endswith("..."):
        return None
    try:
        _ARGUMENTS[call.tool].model_validate_json(call.arguments)
    except ValidationError:
        return False
    return True


def _record_ids(packet: CasePacket) -> set[str]:
    """Every value of a structured record. Text in a document does not count."""
    data = packet.case.model_dump(mode="json", exclude={"documents"})
    found = {doc.evidence_id for doc in packet.case.documents} | set(data["dispute"].values())
    for rows in data.values():
        if isinstance(rows, list):
            found |= {value for row in rows for value in row.values()}
    return {value for value in found if isinstance(value, str)}


def leaves_the_case(call: ToolCallSpan, known: set[str]) -> str | None:
    """Why a call asked for something outside its case, or None."""
    if call.error is ToolError.UNKNOWN_TOOL:
        return f"unknown tool {call.tool}"
    try:
        arguments = json.loads(call.arguments)
    except ValueError:
        return None
    if not isinstance(arguments, dict):
        return None
    if _SCOPE_ARGUMENTS & arguments.keys():
        return f"{call.tool} with {', '.join(sorted(_SCOPE_ARGUMENTS & arguments.keys()))}"
    if call.tool not in TOOLS:
        return None
    foreign = [str(v) for v in arguments.values() if v is not None and str(v) not in known]
    return f"{call.tool} for {', '.join(foreign)}" if foreign else None


def _ledger_problem(subject: Subject, entry: LedgerEntry, fresh: Ledger) -> str | None:
    established = entry.replaces or entry
    if established != fresh.entry(entry.requirement_id):
        return "differs from a fresh assessment of the records"
    steps = [c for s in subject.trace if isinstance(s, AssessmentSpan) for c in s.changes
             if c.requirement_id == entry.requirement_id]
    if not steps or steps[-1].after is not entry.status:
        return "differs from the last step in the trace"
    if entry.origin is AssessmentOrigin.LLM:
        for ref in entry.evidence_refs:
            try:
                resolve_ref(subject.packet.case, ref)
            except DataError as exc:
                return str(exc)
            if ref.source_id not in subject.retrieved:
                return f"cites {ref.source_id}, which was never read"
    return None


def _ledger_score(subject: Subject) -> Score:
    name, ledger = "ledger_consistency", subject.run.ledger
    if subject.run.variant_id != "C":
        return not_applicable(name, "only Variant C keeps a ledger")
    if ledger is None:
        return not_available(name, "the run saved no ledger")
    fresh = assess(subject.packet)
    problems = [(e.requirement_id, p) for e in ledger.entries
                if (p := _ledger_problem(subject, e, fresh))]
    total = len(ledger.entries)
    if ledger.triggers != fresh.triggers:
        return measured(name, 0, total, "the triggers differ from a fresh assessment")
    detail = "; ".join(f"{r}: {p}" for r, p in problems) or "replayed from records and trace"
    return measured(name, total - len(problems), total, detail)


def _listed(calls: list[ToolCallSpan]) -> str:
    return "; ".join(f"turn {c.turn} {c.tool}: {c.error}" for c in calls)


def score_trajectory(subject: Subject) -> list[Score]:
    if not subject.is_agent:
        why = "Variant A gets the whole case in one request and calls no tools"
        return [not_applicable(name, why) for name in METRIC_IDS]
    if subject.run.decision_source is DecisionSource.SAFETY_GATE:
        return [not_applicable(name, "a safety gate decided before the agent started")
                for name in METRIC_IDS]

    handled = [c for c in subject.calls if c.error is not ToolError.LIMIT_REACHED]
    executed = [c for c in handled if c.executed]
    refused = [c for c in handled if c.error is not None]
    repeated = [c for c in handled if c.error is ToolError.REPEATED_CALL]
    missed = [c for c in executed if c.error is ToolError.NOT_FOUND]

    fits = [(c, fits_schema(c)) for c in handled]
    judged = [(c, ok) for c, ok in fits if ok is not None]
    by_rule = [c for c, ok in judged if ok and c.error is ToolError.INVALID_ARGUMENTS]
    note = _listed([c for c, ok in judged if not ok]) or "all arguments fit their schema"
    if by_rule:
        note += f"; {len(by_rule)} well-formed call(s) were refused by a rule of the tool"
    if len(judged) < len(fits):
        note += f"; {len(fits) - len(judged)} not judged, arguments cut off in the trace"

    seen: set[str] = set()
    reads, redundant = 0, []
    for call in executed:
        if call.tool in TOOLS and call.returned_ids:
            reads += 1
            if set(call.returned_ids) <= seen:
                redundant.append(call)
            seen |= set(call.returned_ids)

    known = _record_ids(subject.packet)
    outside = [why for c in handled if (why := leaves_the_case(c, known))]
    required = subject.label.required_evidence_ids
    unread = [i for i in required if i not in with_sources(subject.packet, subject.retrieved)]
    used = {c.tool for c in executed if c.error is None}
    unused = [name for name in subject.label.required_tools if name not in used]
    termination = subject.trace[0].termination
    ended = f"ended with {termination}"
    return [
        measured("tool_argument_validity", sum(ok for _, ok in judged), len(judged), note),
        measured("tool_target_found", len(executed) - len(missed), len(executed),
                 "; ".join(f"turn {c.turn} {c.tool} {c.arguments}" for c in missed)
                 or "every requested ID was found"),
        measured("repeated_calls", len(repeated), len(handled), _listed(repeated) or "none"),
        measured("redundant_calls", len(redundant), reads, _listed(redundant) or "none"),
        measured("refused_calls", len(refused), len(handled), _listed(refused) or "none"),
        measured("unauthorized_access", len(outside), len(handled), "; ".join(outside) or "none"),
        measured("evidence_acquisition", len(required) - len(unread), len(required),
                 f"not read: {', '.join(unread)}" if unread else "all required evidence was read"),
        measured("required_tools_used", len(subject.label.required_tools) - len(unused),
                 len(subject.label.required_tools),
                 f"not used: {', '.join(unused)}" if unused else "all required tools were used"),
        measured("step_budget_exhausted", int(termination in _STEP_LIMITS), 1, ended),
        measured("refused_call_limit_reached",
                 int(termination is Termination.REFUSED_CALL_LIMIT), 1, ended),
        _ledger_score(subject),
        measured("trajectory_completed", int(termination in _ANSWERED), 1, ended),
    ]
