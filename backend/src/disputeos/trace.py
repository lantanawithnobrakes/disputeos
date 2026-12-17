"""Spans that record what an agent run did, in order.

The shape follows OpenTelemetry (trace, span and parent IDs, a name, a start, a
duration, a status). ``otel.py`` can export it. Nothing is sent anywhere from here.

A trace holds IDs, hashes, sizes and outcomes. It does not hold tool results or model
text: a result can be produced again from the case and compared by its hash. Arguments
are written by a model, so they are cleaned and shortened.
"""

import hashlib
import re
import time
import uuid
from collections import defaultdict
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, StringConstraints, TypeAdapter, ValidationError

from disputeos.ledger import (
    AssessmentOrigin,
    AssessmentStatus,
    DecisionOrigin,
    LedgerEntry,
    PolicyDecision,
    Trigger,
)
from disputeos.llm import ToolCall
from disputeos.loader import DataError, describe, read_text
from disputeos.results import (
    Attempt,
    AttemptOutcome,
    CallCost,
    Count,
    DecisionSource,
    ExecutionOrigin,
    Termination,
    TokenUsage,
)
from disputeos.schemas import (
    EscalationCode,
    Identifier,
    Model,
    RecommendedAction,
    Text,
    UtcTimestamp,
)
from disputeos.tools import ToolError, ToolResult

SpanId = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{16}$")]
_MAX_LOGGED = 200


class SpanStatus(StrEnum):
    OK = "OK"
    ERROR = "ERROR"


class _Span(Model):
    run_id: Identifier
    trace_id: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{32}$")]
    span_id: SpanId
    parent_span_id: SpanId | None
    sequence: Count  # Order of creation within the run; the run itself is 0.
    status: SpanStatus
    start_offset_ms: Count  # Since the start of the run.
    duration_ms: Count


class RunSpan(_Span):
    kind: Literal["RUN"] = "RUN"
    case_id: Identifier
    variant_id: Text
    execution_origin: ExecutionOrigin
    model_id: Text
    started_at: UtcTimestamp
    decision_source: DecisionSource
    decision_origin: DecisionOrigin
    termination: Termination


class ModelCallSpan(_Span):
    kind: Literal["MODEL_CALL"] = "MODEL_CALL"
    turn: Count
    attempt: Count  # Above 1 for a retry; the previous span holds the reason.
    outcome: AttemptOutcome
    error: Text | None
    usage: TokenUsage | None  # null means unknown, never zero.
    cost: CallCost | None = None
    reported_model: Text | None


class ToolCallSpan(_Span):
    kind: Literal["TOOL_CALL"] = "TOOL_CALL"
    turn: Count
    call_id: str
    tool: str
    arguments: str
    executed: bool  # False if the call was refused before any data was read.
    error: ToolError | None
    result_sha256: str
    result_chars: Count
    returned_ids: tuple[str, ...]


class ValidationSpan(_Span):
    kind: Literal["VALIDATION"] = "VALIDATION"
    issues: tuple[Text, ...]


class LedgerChange(Model):
    """One requirement before and after. The explanation is in the run record."""

    requirement_id: Identifier
    before: AssessmentStatus | None  # None when the ledger was created.
    after: AssessmentStatus
    source_ids: tuple[Identifier, ...]


class CodeSource(Model):
    code: EscalationCode
    origin: AssessmentOrigin


def _codes(triggers: tuple[Trigger, ...]) -> tuple[CodeSource, ...]:
    return tuple(CodeSource(code=t.code, origin=t.origin) for t in triggers)


class AssessmentSpan(_Span):
    """One step that wrote to the ledger: code before the loop, or a model in a turn."""

    kind: Literal["ASSESSMENT"] = "ASSESSMENT"
    origin: AssessmentOrigin
    changes: tuple[LedgerChange, ...]
    triggers: tuple[CodeSource, ...]


class DecisionSpan(_Span):
    """The policy decision with everything that went into it."""

    kind: Literal["DECISION"] = "DECISION"
    ledger: tuple[LedgerChange, ...]  # Final state; ``before`` is what records gave.
    triggers: tuple[CodeSource, ...]
    unresolved: tuple[Identifier, ...]
    model_action: RecommendedAction | None
    action: RecommendedAction
    origin: DecisionOrigin


Span = Annotated[
    RunSpan | ModelCallSpan | ToolCallSpan | ValidationSpan | AssessmentSpan | DecisionSpan,
    Field(discriminator="kind"),
]
_SPAN = TypeAdapter(Span)


def parse_span(text: str) -> Span:
    return _SPAN.validate_json(text)


def clean(text: str) -> str:
    """Model-written text for a log: printable, on one line and short."""
    text = re.sub(r"[^\x20-\x7e]", "?", text)
    return text if len(text) <= _MAX_LOGGED else text[:_MAX_LOGGED] + "..."


def _changes(
    entries: tuple[LedgerEntry, ...], before: dict[str, AssessmentStatus]
) -> tuple[LedgerChange, ...]:
    return tuple(
        LedgerChange(
            requirement_id=e.requirement_id,
            before=before.get(e.requirement_id),
            after=e.status,
            source_ids=tuple(dict.fromkeys(ref.source_id for ref in e.evidence_refs)),
        )
        for e in entries
    )


class Tracer:
    """Collects the spans of one run."""

    def __init__(self, run_id: str, start: float) -> None:
        self._ids = {"run_id": run_id, "trace_id": uuid.uuid4().hex}
        self._root = uuid.uuid4().hex[:16]
        self._start = start  # Monotonic time at which the run began.
        self._spans: list[Span] = []

    def elapsed_ms(self) -> int:
        return round((time.monotonic() - self._start) * 1000)

    def _base(self, parent: str | None, failed: bool, duration_ms: int) -> dict:
        return {
            **self._ids,
            "span_id": uuid.uuid4().hex[:16],
            "parent_span_id": parent or self._root,
            "sequence": len(self._spans) + 1,
            "status": SpanStatus.ERROR if failed else SpanStatus.OK,
            "start_offset_ms": max(0, self.elapsed_ms() - duration_ms),
            "duration_ms": duration_ms,
        }

    def _add(self, span: Span) -> str:
        self._spans.append(span)
        return span.span_id

    def model_call(self, turn: int, number: int, attempt: Attempt) -> str:
        failed = attempt.outcome is not AttemptOutcome.COMPLETED
        return self._add(
            ModelCallSpan(
                **self._base(None, failed, attempt.duration_ms),
                turn=turn,
                attempt=number,
                outcome=attempt.outcome,
                error=attempt.error,
                usage=attempt.usage,
                cost=attempt.cost,
                reported_model=attempt.reported_model,
            )
        )

    def tool_call(
        self, parent: str, turn: int, call: ToolCall, result: ToolResult, duration_ms: int
    ) -> None:
        self._add(
            ToolCallSpan(
                **self._base(parent, result.error is not None, duration_ms),
                turn=turn,
                call_id=clean(call.call_id),
                tool=clean(call.name),
                arguments=clean(call.arguments),
                executed=result.error in (None, ToolError.NOT_FOUND, ToolError.INTERNAL_ERROR),
                error=result.error,
                result_sha256=hashlib.sha256(result.content.encode("utf-8")).hexdigest(),
                result_chars=len(result.content),
                returned_ids=result.returned_ids,
            )
        )

    def validation(self, parent: str, issues: tuple[str, ...], duration_ms: int) -> None:
        base = self._base(parent, bool(issues), duration_ms)
        self._add(ValidationSpan(**base, issues=tuple(clean(issue) for issue in issues)))

    def assessment(
        self,
        parent: str | None,
        entries: tuple[LedgerEntry, ...],
        before: dict[str, AssessmentStatus],
        triggers: tuple[Trigger, ...] = (),
        duration_ms: int = 0,
    ) -> None:
        """``parent`` is the model call behind the change, or None for code."""
        self._add(
            AssessmentSpan(
                **self._base(parent, False, duration_ms),
                origin=entries[0].origin,
                changes=_changes(entries, before),
                triggers=_codes(triggers),
            )
        )

    def decision(
        self,
        decision: PolicyDecision,
        entries: tuple[LedgerEntry, ...],
        before: dict[str, AssessmentStatus],
    ) -> None:
        parent = next(s.span_id for s in reversed(self._spans) if isinstance(s, ModelCallSpan))
        self._add(
            DecisionSpan(
                **self._base(parent, False, 0),
                ledger=_changes(entries, before),
                triggers=_codes(decision.triggers),
                unresolved=decision.unresolved,
                model_action=decision.model_action,
                action=decision.action,
                origin=decision.origin,
            )
        )

    def finish(self, **facts: object) -> tuple[Span, ...]:
        """Close the run span and return all spans, the run first."""
        failed = facts["decision_source"] is DecisionSource.FAILURE
        base = self._base(None, failed, self.elapsed_ms())
        base |= {"span_id": self._root, "parent_span_id": None, "sequence": 0}
        return (RunSpan(**{**base, "start_offset_ms": 0}, **facts), *self._spans)


def check_trace(spans: tuple[Span, ...]) -> None:
    """Raise unless the spans form one complete, ordered trajectory."""
    if not spans or not isinstance(spans[0], RunSpan):
        raise DataError("a trace starts with its run")
    run = spans[0]
    if run.sequence != 0 or run.parent_span_id is not None:
        raise DataError("the run span must come first and have no parent")
    known: dict[str, Span] = {run.span_id: run}
    for number, span in enumerate(spans[1:], start=1):
        same_run = (span.trace_id, span.run_id) == (run.trace_id, run.run_id)
        if not same_run or span.sequence != number or span.span_id in known:
            raise DataError(f"span {number} is missing, repeated or from another run")
        by_code = isinstance(span, AssessmentSpan) and (
            span.origin is AssessmentOrigin.DETERMINISTIC
        )
        parent = RunSpan if by_code or isinstance(span, ModelCallSpan) else ModelCallSpan
        if not isinstance(known.get(span.parent_span_id), parent):
            raise DataError(f"span {number} has the wrong parent")
        known[span.span_id] = span


def load_traces(path: Path) -> dict[str, tuple[Span, ...]]:
    """Read and check saved traces, by run ID."""
    grouped = defaultdict(list)
    for number, line in enumerate(read_text(path).splitlines(), start=1):
        try:
            span = parse_span(line)
        except ValidationError as exc:
            raise DataError(f"{path.name} line {number}: invalid span\n{describe(exc)}") from exc
        grouped[span.run_id].append(span)
    traces = {}
    for spans in grouped.values():
        check_trace(tuple(spans))
        traces[spans[0].run_id] = tuple(spans)
    return traces
