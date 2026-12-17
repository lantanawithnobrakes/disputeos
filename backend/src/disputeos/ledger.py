"""The evidence ledger: what is known about each policy requirement, and who says so.

A reference shows where an assessment looked. It does not prove that the source
supports the assessment.
"""

from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import Field, StringConstraints, model_validator

from disputeos.schemas import (
    EscalationCode,
    EvidenceRef,
    Identifier,
    Model,
    RecommendedAction,
    Text,
)


class AssessmentStatus(StrEnum):
    SATISFIED = "SATISFIED"
    MISSING = "MISSING"  # No qualifying evidence, or a record that fails a policy rule.
    CONTRADICTED = "CONTRADICTED"  # A record affirmatively shows the opposite.
    AMBIGUOUS = "AMBIGUOUS"  # Evidence exists, but sources disagree or a link is uncertain.
    UNEVALUATED = "UNEVALUATED"  # Nobody has answered it yet. Never a statement about the case.


class AssessmentOrigin(StrEnum):
    DETERMINISTIC = "DETERMINISTIC"
    LLM = "LLM"


class DecisionOrigin(StrEnum):
    """What the final action rests on."""

    MODEL = "MODEL"  # The model's own recommendation, accepted after the shared checks.
    DETERMINISTIC = "DETERMINISTIC"  # A gate, or an action that follows from records alone.
    HYBRID = "HYBRID"  # Policy rules over a ledger that needed the model's assessments.
    FAIL_SAFE = "FAIL_SAFE"  # The run failed; escalation is the default.


# What structured records settle. The model may dispute it but cannot replace it.
SETTLED = frozenset(
    {AssessmentStatus.SATISFIED, AssessmentStatus.MISSING, AssessmentStatus.CONTRADICTED}
)
# The only ways to dispute them. Each one leads to ESCALATE if the requirement matters:
# the sources disagree, or a source shows that the record behind it is unreliable.
_DISPUTES = {(status, AssessmentStatus.AMBIGUOUS) for status in SETTLED} | {
    (AssessmentStatus.SATISFIED, AssessmentStatus.MISSING)
}
AmbiguityCode = Literal[EscalationCode.CONFLICTING_EVIDENCE, EscalationCode.AMBIGUOUS_LINKAGE]


class LedgerEntry(Model):
    requirement_id: Identifier
    policy_version: Annotated[str, StringConstraints(pattern=r"^\d+\.\d+\.\d+$")]
    status: AssessmentStatus
    origin: AssessmentOrigin
    evidence_refs: tuple[EvidenceRef, ...]
    explanation: Text
    ambiguity: AmbiguityCode | None = None  # Why an AMBIGUOUS requirement is not settled.
    replaces: Self | None = None  # The deterministic entry that a model's entry follows.

    @model_validator(mode="after")
    def _is_grounded(self) -> Self:
        unsourced = (AssessmentStatus.MISSING, AssessmentStatus.UNEVALUATED)
        if not self.evidence_refs and self.status not in unsourced:
            raise ValueError(f"{self.status} needs an evidence reference")
        if (self.status is AssessmentStatus.AMBIGUOUS) != (self.ambiguity is not None):
            raise ValueError("AMBIGUOUS, and only that, needs its escalation code")
        if len({(ref.target(), ref.quote) for ref in self.evidence_refs}) < len(self.evidence_refs):
            raise ValueError("an entry cites the same source twice")
        before = self.replaces
        if (self.origin is AssessmentOrigin.LLM) != (before is not None):
            raise ValueError("a model's entry, and only that, keeps the entry it follows")
        if before is None:
            return self
        same = (self.requirement_id, self.policy_version)
        if same != (before.requirement_id, before.policy_version) or before.replaces is not None:
            raise ValueError("a model's entry follows the deterministic one for its requirement")
        if self.status is AssessmentStatus.UNEVALUATED:
            raise ValueError("a model's entry must be an assessment")
        if before.status in SETTLED and (before.status, self.status) not in _DISPUTES:
            raise ValueError("a settled requirement can be disputed, but not replaced")
        if self.is_dispute and not self.evidence_refs:
            raise ValueError("a dispute needs the source that disagrees")
        return self

    @property
    def is_dispute(self) -> bool:
        """A source that the model cites speaks against what the structured records say."""
        return self.replaces is not None and self.replaces.status in SETTLED


class Trigger(Model):
    """One reason to escalate, with its source."""

    code: EscalationCode
    origin: AssessmentOrigin
    evidence_refs: tuple[EvidenceRef, ...]
    explanation: Text


class Ledger(Model):
    policy_id: Identifier
    entries: Annotated[tuple[LedgerEntry, ...], Field(min_length=1)]  # In policy order.
    triggers: tuple[Trigger, ...]  # Established by structured records.

    @model_validator(mode="after")
    def _has_one_entry_per_requirement(self) -> Self:
        if len({entry.requirement_id for entry in self.entries}) != len(self.entries):
            raise ValueError("a requirement has more than one ledger entry")
        return self

    def entry(self, requirement_id: str) -> LedgerEntry | None:
        return next((e for e in self.entries if e.requirement_id == requirement_id), None)

    def with_entry(self, new: LedgerEntry) -> "Ledger":
        entries = [new if e.requirement_id == new.requirement_id else e for e in self.entries]
        return Ledger(policy_id=self.policy_id, entries=tuple(entries), triggers=self.triggers)


class PolicyDecision(Model):
    """What the policy precedence yields for one ledger. Advice for a reviewer, no more."""

    action: RecommendedAction
    origin: Literal[DecisionOrigin.DETERMINISTIC, DecisionOrigin.HYBRID]
    triggers: tuple[Trigger, ...]
    missing: tuple[Identifier, ...]  # Requirements behind MISSING_CRITICAL_EVIDENCE.
    unresolved: tuple[Identifier, ...]  # Material requirements that nobody assessed.
    model_action: RecommendedAction | None  # What the model recommended, for comparison.

    @property
    def codes(self) -> tuple[EscalationCode, ...]:
        return tuple(dict.fromkeys(trigger.code for trigger in self.triggers))
