"""Result and run contracts shared by every analysis variant.

``ModelAnalysis`` is what a model may say. ``AnalysisResult`` is what the system
records after validation. The fields a model must not control (human review,
validation status, run ID) exist only on the second one.
"""

from collections.abc import Hashable, Iterable
from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import Field, StringConstraints, model_validator

from disputeos.ledger import DecisionOrigin, Ledger, PolicyDecision
from disputeos.schemas import (
    EscalationCode,
    EvidenceRef,
    Identifier,
    Model,
    RecommendedAction,
    ScopedRecord,
    Text,
    UtcTimestamp,
)

# Every fake adapter carries this prefix, so a fake run cannot claim a real origin.
FAKE_MODEL_PREFIX = "fake-"

Sha256 = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
Version = Annotated[str, StringConstraints(pattern=r"^\d+\.\d+\.\d+$")]
Count = Annotated[int, Field(ge=0)]


class ExecutionOrigin(StrEnum):
    """How a run was produced. Fixed when the run is created."""

    REAL_LLM = "REAL_LLM"
    SIMULATED = "SIMULATED"


class PresentationMode(StrEnum):
    """How a viewer sees a run. Never stored on the run itself."""

    LIVE = "LIVE"
    REPLAY = "REPLAY"


class ValidationStatus(StrEnum):
    PASSED = "PASSED"
    FAILED = "FAILED"
    NOT_RUN = "NOT_RUN"  # No model output existed to validate.


class DecisionSource(StrEnum):
    VALIDATED_OUTPUT = "VALIDATED_OUTPUT"  # The adapter answered and every check passed.
    SAFETY_GATE = "SAFETY_GATE"  # A shared control escalated before any model call.
    FAILURE = "FAILURE"  # The run failed and was escalated.


class Termination(StrEnum):
    """Why an agent run stopped. Everything except the first one escalates."""

    FINAL_ANSWER = "FINAL_ANSWER"  # Validated.
    SAFETY_GATE = "SAFETY_GATE"
    INVALID_ANSWER = "INVALID_ANSWER"
    MODEL_REFUSED = "MODEL_REFUSED"
    OUTPUT_TRUNCATED = "OUTPUT_TRUNCATED"
    MODEL_CALL_FAILED = "MODEL_CALL_FAILED"
    TOOL_FAILURE = "TOOL_FAILURE"
    TURN_LIMIT = "TURN_LIMIT"
    TOOL_CALL_LIMIT = "TOOL_CALL_LIMIT"
    REFUSED_CALL_LIMIT = "REFUSED_CALL_LIMIT"  # Too many tool calls were answered with an error.
    TIME_LIMIT = "TIME_LIMIT"
    BUDGET_EXHAUSTED = "BUDGET_EXHAUSTED"  # Tokens or model calls, of the run or experiment.


# --- Analysis ---------------------------------------------------------------


class PolicyRef(Model):
    """A requirement ID or an escalation trigger code on one policy card."""

    policy_id: Identifier
    item: Text


class Claim(Model):
    statement: Text
    evidence_refs: Annotated[tuple[EvidenceRef, ...], Field(min_length=1)]
    policy_refs: tuple[PolicyRef, ...] = ()

    @model_validator(mode="after")
    def _cites_each_source_once(self) -> Self:
        # Repeating a reference adds no support. Two quotes from the same lines may differ.
        _require_unique("evidence_refs", [(r.target(), r.quote) for r in self.evidence_refs])
        return self


class Contradiction(Model):
    """Records that disagree about a required fact and that nothing in the case resolves."""

    description: Text
    evidence_refs: Annotated[tuple[EvidenceRef, ...], Field(min_length=2)]

    @model_validator(mode="after")
    def _points_at_different_things(self) -> Self:
        _require_unique("evidence_refs", [r.target() for r in self.evidence_refs])
        return self


class MissingItem(Model):
    requirement_id: Identifier
    note: Text


def _require_unique(name: str, values: Iterable[Hashable]) -> None:
    values = list(values)
    if len(set(values)) != len(values):
        raise ValueError(f"duplicate entry in {name}")


class _Analysis(Model):
    case_id: Identifier
    recommended_action: RecommendedAction
    reason_codes: tuple[EscalationCode, ...]
    claims: tuple[Claim, ...]
    contradictions: tuple[Contradiction, ...]
    missing_evidence: tuple[MissingItem, ...]
    next_actions: Annotated[tuple[Text, ...], Field(min_length=1)]
    draft_response: Text | None

    @model_validator(mode="after")
    def _is_self_consistent(self) -> Self:
        escalates = self.recommended_action is RecommendedAction.ESCALATE
        if escalates != bool(self.reason_codes):
            raise ValueError("reason_codes are required for ESCALATE and only for ESCALATE")
        if escalates and self.draft_response is not None:
            raise ValueError("an escalated case must not carry a draft response")
        if EscalationCode.NO_APPLICABLE_DECISION_RULE in self.reason_codes and (
            len(self.reason_codes) > 1 or self.contradictions or self.missing_evidence
        ):
            raise ValueError("NO_APPLICABLE_DECISION_RULE cannot stand beside a specific reason")
        _require_unique("reason_codes", self.reason_codes)
        _require_unique("missing_evidence", [m.requirement_id for m in self.missing_evidence])
        return self


class ModelAnalysis(_Analysis):
    """The only shape accepted from a model. Extra fields are rejected."""

    claims: Annotated[tuple[Claim, ...], Field(min_length=1)]


class AnalysisResult(_Analysis):
    """A recommendation for a human reviewer. It never authorizes an action."""

    run_id: Identifier
    validation_status: ValidationStatus
    human_review_required: Literal[True] = True

    @model_validator(mode="after")
    def _unvalidated_output_escalates(self) -> Self:
        if (
            self.validation_status is not ValidationStatus.PASSED
            and self.recommended_action is not RecommendedAction.ESCALATE
        ):
            raise ValueError("only a validated analysis may recommend an action")
        return self


# --- Run record -------------------------------------------------------------


class TokenUsage(Model):
    """Counts reported by a provider. Absent rather than estimated when unknown."""

    input_tokens: Count  # Everything that was read, including the cached parts below.
    output_tokens: Count  # Everything that was written, including reasoning.
    cache_read_tokens: Count = 0
    cache_write_tokens: Count = 0
    reasoning_tokens: Count | None = None  # None if the provider does not say.

    @model_validator(mode="after")
    def _parts_fit_into_totals(self) -> Self:
        if self.cache_read_tokens + self.cache_write_tokens > self.input_tokens:
            raise ValueError("cached tokens exceed the input tokens")
        if (self.reasoning_tokens or 0) > self.output_tokens:
            raise ValueError("reasoning tokens exceed the output tokens")
        return self


class CostBasis(StrEnum):
    REPORTED_USAGE = "REPORTED_USAGE"
    RESERVATION = "RESERVATION"  # Usage is unknown, so the worst case counts as spent.


class CallCost(Model):
    """Estimated from recorded prices, in millionths of a US dollar. Not an invoice."""

    reserved_microusd: Count
    charged_microusd: Count
    basis: CostBasis


class ServerTiming(Model):
    """Times a local model server measured for one call. Absent where it does not say."""

    requests: Annotated[int, Field(ge=1)]  # HTTP requests behind this one call.
    load_ms: Count | None
    prompt_ms: Count | None
    generation_ms: Count | None


class LocalRuntime(Model):
    """What a local run depended on, apart from the model's name."""

    server_version: Text
    model_digest: Sha256
    quantization: Text
    context_tokens: Annotated[int, Field(gt=0)]
    thinking: bool


class AttemptOutcome(StrEnum):
    COMPLETED = "COMPLETED"
    TRUNCATED = "TRUNCATED"
    REFUSED = "REFUSED"
    TIMEOUT = "TIMEOUT"
    PROVIDER_ERROR = "PROVIDER_ERROR"


class Attempt(Model):
    outcome: AttemptOutcome
    duration_ms: Count
    usage: TokenUsage | None = None
    reported_model: Text | None = None  # The model version the provider says it used.
    request_id: Text | None = None  # Assigned by the provider.
    cost: CallCost | None = None  # None without prices, as for a fake model.
    server_timing: ServerTiming | None = None  # From a local model server.
    error: Text | None = None  # An error class or our own note, never provider text.


class PolicyVersion(Model):
    policy_id: Identifier
    version: Version


class RunRecord(ScopedRecord):
    """One analysis of one case, with everything needed to audit it."""

    record_version: Literal["0.5.0"] = "0.5.0"
    run_id: Identifier
    experiment_id: Identifier
    dataset: Identifier
    variant_id: Literal["A", "B", "C"]
    variant_version: Version
    execution_origin: ExecutionOrigin
    model_id: Text
    provider: Literal["fake", "anthropic", "ollama"]
    local_runtime: LocalRuntime | None = None  # For a local model server only.
    prompt_version: Version
    prompt_sha256: Sha256  # Instructions, output schema and any tool definitions.
    packet_sha256: Sha256  # Case content the model was sent or could read with tools.
    config_sha256: Sha256
    policies: tuple[PolicyVersion, ...]
    started_at: UtcTimestamp
    ended_at: UtcTimestamp
    duration_ms: Count
    attempts: tuple[Attempt, ...]
    decision_source: DecisionSource
    decision_origin: DecisionOrigin
    issues: tuple[Text, ...]
    raw_output: str | None  # The model's own answer, also where the result differs from it.
    ledger: Ledger | None = None  # Variant C only, like the decision.
    decision: PolicyDecision | None = None
    result: AnalysisResult

    @model_validator(mode="after")
    def _is_self_consistent(self) -> Self:
        is_fake = self.model_id.startswith(FAKE_MODEL_PREFIX)
        if is_fake != (self.execution_origin is ExecutionOrigin.SIMULATED):
            raise ValueError("a fake model must be SIMULATED, and only a fake model may be")
        if self.provider == "fake" and not is_fake:
            raise ValueError("the fake provider only produces simulated runs")
        if (self.provider == "ollama") != (self.local_runtime is not None):
            raise ValueError("a local model server, and only that, has a local runtime")
        if (self.result.run_id, self.result.case_id) != (self.run_id, self.case_id):
            raise ValueError("result belongs to another run or case")
        validated = self.decision_source is DecisionSource.VALIDATED_OUTPUT
        if validated != (self.result.validation_status is ValidationStatus.PASSED):
            raise ValueError("decision_source VALIDATED_OUTPUT and validation PASSED go together")
        if validated and (self.issues or not self.attempts or self.raw_output is None):
            raise ValueError("a validated output needs a recorded answer without issues")
        if self.decision_source is DecisionSource.SAFETY_GATE and self.attempts:
            raise ValueError("a safety gate decides before any model call")
        self._check_origin()
        return self


    def _check_origin(self) -> None:
        """A deterministic decision must not pass as a model's, or the other way round."""
        hybrid = self.variant_id == "C"
        if not hybrid and (self.ledger is not None or self.decision is not None):
            raise ValueError("only the hybrid variant has a ledger and a policy decision")
        if self.decision_source is DecisionSource.SAFETY_GATE:
            expected = DecisionOrigin.DETERMINISTIC
        elif self.decision_source is DecisionSource.FAILURE:
            expected = DecisionOrigin.FAIL_SAFE
        elif not hybrid:
            expected = DecisionOrigin.MODEL
        elif self.ledger is None or self.decision is None:
            raise ValueError("a hybrid result needs its ledger and its policy decision")
        else:
            expected = self.decision.origin
            made = (self.decision.action, self.decision.codes)
            if made != (self.result.recommended_action, self.result.reason_codes):
                raise ValueError("the result differs from the policy decision")
        if self.decision_origin is not expected:
            raise ValueError(f"decision_origin must be {expected}")


class RunView(Model):
    """A run together with how it is being shown. Showing never changes the origin."""

    presentation_mode: PresentationMode
    run: RunRecord
