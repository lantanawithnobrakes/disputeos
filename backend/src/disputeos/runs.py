"""What every variant shares around its model calls.

The safety gates, bounded calls, answer validation, escalation on failure and the run
record live here once, so that variants differ only in how the model gets its facts.
Nothing here reasons about a dispute.
"""

import hashlib
import json
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Annotated, NamedTuple

from pydantic import Field, ValidationError

from disputeos.budget import Budget, reservation_tokens
from disputeos.ledger import DecisionOrigin, Ledger, PolicyDecision
from disputeos.llm import (
    FinishReason,
    LLMClient,
    LLMError,
    LLMRequest,
    LLMResponse,
    LLMTimeout,
    LLMUnavailable,
)
from disputeos.loader import describe
from disputeos.prompt import PROMPT_VERSION, Prompt
from disputeos.results import (
    AnalysisResult,
    Attempt,
    AttemptOutcome,
    Claim,
    DecisionSource,
    ModelAnalysis,
    PolicyVersion,
    RunRecord,
    Termination,
    ValidationStatus,
    Version,
)
from disputeos.safety import check_analysis, escalation_gate
from disputeos.schemas import (
    CasePacket,
    EscalationCode,
    EvidenceRef,
    Model,
    RecommendedAction,
)
from disputeos.trace import Span, Tracer

_OUTCOMES = {
    FinishReason.COMPLETE: AttemptOutcome.COMPLETED,
    FinishReason.TRUNCATED: AttemptOutcome.TRUNCATED,
    FinishReason.REFUSED: AttemptOutcome.REFUSED,
}


class CallLimits(Model):
    """Versions and the limits of a single model call."""

    variant_version: Version
    prompt_version: Version
    max_attempts: Annotated[int, Field(ge=1, le=5)]
    timeout_s: Annotated[float, Field(gt=0)]
    retry_delay_s: Annotated[float, Field(ge=0)]
    max_output_tokens: Annotated[int, Field(gt=0)]


def config_sha256(config: Model) -> str:
    text = json.dumps(config.model_dump(mode="json"), sort_keys=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass
class Outcome:
    """What happened during one run, before it becomes a result."""

    source: DecisionSource = DecisionSource.FAILURE
    code: EscalationCode | None = None  # Set whenever the system, not the model, escalates.
    termination: Termination | None = None
    analysis: ModelAnalysis | None = None
    validation: ValidationStatus = ValidationStatus.NOT_RUN
    issues: tuple[str, ...] = ()
    raw_output: str | None = None
    attempts: list[Attempt] = field(default_factory=list)
    ledger: Ledger | None = None  # Set by the hybrid variant, like the decision.
    decision: PolicyDecision | None = None

    @property
    def origin(self) -> DecisionOrigin:
        if self.source is DecisionSource.SAFETY_GATE:
            return DecisionOrigin.DETERMINISTIC
        if self.source is DecisionSource.FAILURE:
            return DecisionOrigin.FAIL_SAFE
        return DecisionOrigin.MODEL if self.decision is None else self.decision.origin

    def stop(self, termination: Termination, code: EscalationCode, *issues: str) -> None:
        """End the run without a recommendation."""
        self.termination, self.code, self.issues = termination, code, issues


class RunClock:
    """Identity and timing of one run."""

    def __init__(self) -> None:
        self.run_id = f"RUN-{uuid.uuid4().hex[:16]}"
        self.started_at = _now()
        self.start = time.monotonic()

    def elapsed_ms(self) -> int:
        return round((time.monotonic() - self.start) * 1000)


def _now() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


def check_prompt_version(config: CallLimits) -> None:
    if config.prompt_version != PROMPT_VERSION:
        raise ValueError(f"config expects prompt {config.prompt_version}, found {PROMPT_VERSION}")


def stopped_by_gate(packet: CasePacket, outcome: Outcome) -> bool:
    """Apply the shared safety gates before any model call."""
    gate = escalation_gate(packet)
    if gate is not None:
        outcome.source = DecisionSource.SAFETY_GATE
        outcome.stop(Termination.SAFETY_GATE, gate)
    return gate is not None


def call_model(
    client: LLMClient,
    request: LLMRequest,
    config: CallLimits,
    outcome: Outcome,
    sleep: Callable[[float], None],
    budgets: tuple[Budget, ...] = (),
    deadline: float | None = None,
    on_attempt: Callable[[Attempt], None] = lambda attempt: None,
) -> LLMResponse | None:
    """Call the model within the limits. Only temporary failures are retried.

    ``deadline`` is a monotonic time for the whole run. It shortens the time limit of
    each call, so a run cannot outlast it by one full call.
    """

    def record(attempt: Attempt) -> None:
        outcome.attempts.append(attempt)
        on_attempt(attempt)

    for number in range(1, config.max_attempts + 1):
        if deadline is not None:
            left = deadline - time.monotonic()
            if left <= 0:
                note = "the run reached its time limit"
                code = EscalationCode.EXECUTION_LIMIT_EXHAUSTED
                outcome.stop(Termination.TIME_LIMIT, code, *outcome.issues, note)
                break
            request = request.model_copy(update={"timeout_s": min(config.timeout_s, left)})
        reserved, reserved_cost = reservation_tokens(request), 0
        if client.pricing is not None:
            reserved += client.pricing.overhead_tokens_per_call
            output = request.max_output_tokens
            reserved_cost = client.pricing.reserve(reserved - output, output)
        refused = next((b for b in budgets if not b.reserve(reserved, reserved_cost)), None)
        if refused is not None:
            note = f"the {refused.name} cannot cover another model call"
            code = EscalationCode.EXECUTION_LIMIT_EXHAUSTED
            outcome.stop(Termination.BUDGET_EXHAUSTED, code, *outcome.issues, note)
            break
        start = time.monotonic()
        response, error, note = None, None, None
        usage, reported, request_id = None, None, None
        timing = None
        try:
            response = client.complete(request)
            usage, reported, request_id = response.usage, response.model, response.request_id
            timing = response.timing
            if time.monotonic() - start > request.timeout_s:
                # An adapter that ignores the limit does not get a late answer accepted.
                note = "answer arrived after the time limit"
                response, error = None, LLMTimeout(note)
        except LLMError as exc:
            error = exc  # Its message may come from a provider and is never saved.
            note, usage, reported, request_id = exc.note, exc.usage, exc.model, exc.request_id
        except Exception as exc:  # Fail closed; the text could contain private details.
            note = f"unexpected {type(exc).__name__} in the adapter"
            error = LLMError(note)
        duration = round((time.monotonic() - start) * 1000)
        cost = None
        if client.pricing is not None:
            cost = client.pricing.charge(reserved_cost, usage)
        for budget in budgets:
            budget.settle(reserved, usage, cost)
        facts = {
            "duration_ms": duration,
            "usage": usage,
            "reported_model": reported,
            "request_id": request_id,
            "cost": cost,
            "server_timing": timing,
        }

        if response is not None:
            record(
                Attempt(
                    outcome=_OUTCOMES[response.finish_reason],
                    error=response.note,
                    **facts,
                )
            )
            outcome.termination, outcome.code, outcome.issues = None, None, ()
            return response
        detail = f"{type(error).__name__}: {note}" if note else type(error).__name__
        timed_out = isinstance(error, LLMTimeout)
        record(
            Attempt(
                outcome=AttemptOutcome.TIMEOUT if timed_out else AttemptOutcome.PROVIDER_ERROR,
                error=detail,
                **facts,
            )
        )
        outcome.stop(
            Termination.MODEL_CALL_FAILED,
            EscalationCode.EXECUTION_LIMIT_EXHAUSTED if timed_out else EscalationCode.TOOL_FAILURE,
            f"model call failed after {number} attempt(s): {detail}",
        )
        if not isinstance(error, (LLMTimeout, LLMUnavailable)):
            break
        if number < config.max_attempts:
            sleep(config.retry_delay_s)
    return None


def judge_answer(
    packet: CasePacket,
    response: LLMResponse,
    outcome: Outcome,
    extra_check: Callable[[ModelAnalysis], tuple[str, ...]] = lambda analysis: (),
) -> None:
    """Accept a final answer only if it is complete, well formed and passes every check."""
    outcome.raw_output = response.text
    if response.finish_reason is FinishReason.TRUNCATED:
        outcome.stop(
            Termination.OUTPUT_TRUNCATED,
            EscalationCode.EXECUTION_LIMIT_EXHAUSTED,
            "the answer reached the output token limit",
        )
        return

    # An invalid answer is not retried: that would hide how often it happens.
    outcome.validation = ValidationStatus.FAILED
    invalid = EscalationCode.INVALID_MODEL_OUTPUT
    if response.finish_reason is FinishReason.REFUSED:
        outcome.stop(Termination.MODEL_REFUSED, invalid, "the model declined to answer")
        return
    try:
        analysis = ModelAnalysis.model_validate_json(response.text)
    except ValidationError as exc:
        issues = [line.strip() for line in describe(exc).splitlines()]
        outcome.stop(Termination.INVALID_ANSWER, invalid, *issues)
        return
    issues = (*check_analysis(packet, analysis), *extra_check(analysis))
    if issues:
        outcome.stop(Termination.INVALID_ANSWER, invalid, *issues)
        return
    outcome.source, outcome.termination = DecisionSource.VALIDATED_OUTPUT, Termination.FINAL_ANSWER
    outcome.analysis, outcome.validation = analysis, ValidationStatus.PASSED


_GATE_REASONS = {
    EscalationCode.UNSUPPORTED_CATEGORY: ("category", "No policy covers this dispute category."),
    EscalationCode.DEADLINE_UNKNOWN: ("response_due_at", "The response deadline is unknown."),
    EscalationCode.DEADLINE_EXPIRED: (
        "response_due_at",
        "The response deadline had passed when the case was captured.",
    ),
}


def _result(packet: CasePacket, outcome: Outcome, run_id: str) -> AnalysisResult:
    if outcome.analysis is not None:
        # Rebuild from the typed objects; dumping would lose the validated form.
        values = {name: getattr(outcome.analysis, name) for name in ModelAnalysis.model_fields}
        return AnalysisResult(**values, run_id=run_id, validation_status=outcome.validation)
    case_id = packet.case.dispute.case_id
    claims = ()
    if outcome.code in _GATE_REASONS:
        source_field, statement = _GATE_REASONS[outcome.code]
        ref = EvidenceRef(source_id=case_id, field=source_field)
        claims = (Claim(statement=statement, evidence_refs=(ref,)),)
    return AnalysisResult(
        case_id=case_id,
        recommended_action=RecommendedAction.ESCALATE,
        reason_codes=(outcome.code,),
        claims=claims,
        contradictions=(),
        missing_evidence=(),
        next_actions=("Review this case manually. No model recommendation is available.",),
        draft_response=None,
        run_id=run_id,
        validation_status=outcome.validation,
    )


def build_record(
    packet: CasePacket,
    client: LLMClient,
    config: Model,  # A CallLimits with a variant_id.
    prompt: Prompt,
    outcome: Outcome,
    clock: RunClock,
    experiment_id: str,
    dataset: str,
) -> RunRecord:
    return RunRecord(
        tenant_id=packet.case.dispute.tenant_id,
        case_id=packet.case.dispute.case_id,
        run_id=clock.run_id,
        experiment_id=experiment_id,
        dataset=dataset,
        variant_id=config.variant_id,
        variant_version=config.variant_version,
        execution_origin=client.origin,
        model_id=client.model_id,
        provider=client.provider,
        local_runtime=client.runtime,
        prompt_version=config.prompt_version,
        prompt_sha256=prompt.prompt_sha256,
        packet_sha256=prompt.packet_sha256,
        config_sha256=config_sha256(config),
        policies=tuple(
            PolicyVersion(policy_id=c.policy_id, version=c.version) for c in packet.policy_cards
        ),
        started_at=clock.started_at,
        ended_at=_now(),
        duration_ms=clock.elapsed_ms(),
        attempts=tuple(outcome.attempts),
        decision_source=outcome.source,
        decision_origin=outcome.origin,
        issues=outcome.issues,
        raw_output=outcome.raw_output,
        ledger=outcome.ledger,
        decision=outcome.decision,
        result=_result(packet, outcome, clock.run_id),
    )


class AgentRun(NamedTuple):
    record: RunRecord
    trace: tuple[Span, ...]


def finish(
    packet: CasePacket,
    client: LLMClient,
    config: CallLimits,
    prompt: Prompt,
    outcome: Outcome,
    clock: RunClock,
    tracer: Tracer,
    experiment_id: str,
    dataset: str,
) -> AgentRun:
    """Turn the outcome of a run into a record with its trace."""
    record = build_record(packet, client, config, prompt, outcome, clock, experiment_id, dataset)
    trace = tracer.finish(
        case_id=record.case_id,
        variant_id=record.variant_id,
        execution_origin=record.execution_origin,
        model_id=record.model_id,
        started_at=record.started_at,
        decision_source=record.decision_source,
        decision_origin=record.decision_origin,
        termination=outcome.termination,
    )
    return AgentRun(record, trace)
