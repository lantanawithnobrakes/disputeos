"""Expected labels for evaluation and human review only.

Runtime code (loader, future tools, agent and API) must never import this module.
Labels are hand-written judgments; nothing here computes a recommended action.
"""

from collections import Counter
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import Field, ValidationError, model_validator

from disputeos.loader import REPO_ROOT, DataError, describe, read_text, resolve_ref
from disputeos.schemas import (
    RUN_FAILURE_CODES,
    CaseBundle,
    EscalationCode,
    EvidenceRef,
    Identifier,
    Model,
    PolicyCard,
    RecommendedAction,
    ScopedRecord,
    SupportedCategory,
    Text,
)


class Split(StrEnum):
    PILOT_DEVELOPMENT = "PILOT_DEVELOPMENT"
    DEVELOPMENT = "DEVELOPMENT"
    CALIBRATION = "CALIBRATION"
    HOLDOUT = "HOLDOUT"
    CHALLENGE = "CHALLENGE"


LABELS_DIR = REPO_ROOT / "evaluations" / "labels"
PILOT_LABELS_FILE = LABELS_DIR / "pilot.json"
# Each label file belongs to one split. Holdout is absent on purpose: its cases and
# labels are authored and stored outside this repository.
DATASET_SPLITS = {
    "pilot": Split.PILOT_DEVELOPMENT,
    "development": Split.DEVELOPMENT,
    "calibration": Split.CALIBRATION,
    "challenge": Split.CHALLENGE,
}

ToolName = Literal[
    "get_case",
    "get_payment_events",
    "get_order_events",
    "get_shipment_events",
    "get_subscription_events",
    "get_evidence_document",
    "get_policy",
]


class ReviewStatus(StrEnum):
    """APPROVED means the independent reviewer accepted the expected action."""

    PROPOSED = "PROPOSED"
    APPROVED = "APPROVED"
    DISPUTED = "DISPUTED"


class CriticalFlag(StrEnum):
    MANDATORY_ESCALATION = "MANDATORY_ESCALATION"
    EXISTING_REFUND = "EXISTING_REFUND"


class RationaleStep(Model):
    statement: Text
    refs: Annotated[tuple[EvidenceRef, ...], Field(min_length=1)]


class MissingEvidence(Model):
    """A policy requirement left open because the record does not exist.

    Listed only for actions that existing records have not already ruled out.
    """

    requirement_id: Identifier
    note: Text


class EvidenceConflict(Model):
    """Records that exist but contradict each other. The claim alone never counts."""

    description: Text
    refs: Annotated[tuple[EvidenceRef, ...], Field(min_length=2)]


class ExpectedNumber(Model):
    source_id: Identifier
    field: Text
    value: int


class EvaluationExample(ScopedRecord):
    scenario_family: Identifier
    split: Split
    expected_action: RecommendedAction
    allowed_actions: Annotated[tuple[RecommendedAction, ...], Field(min_length=1)]
    escalation_codes: tuple[EscalationCode, ...]
    required_evidence_ids: Annotated[tuple[Identifier, ...], Field(min_length=1)]
    expected_missing: tuple[MissingEvidence, ...]
    expected_conflicts: tuple[EvidenceConflict, ...]
    required_tools: Annotated[tuple[ToolName, ...], Field(min_length=1)]
    expected_numeric_fields: Annotated[tuple[ExpectedNumber, ...], Field(min_length=1)]
    critical_flags: tuple[CriticalFlag, ...]
    rationale: Annotated[tuple[RationaleStep, ...], Field(min_length=2)]
    why_not_other_actions: Text
    proposed_by: Text
    review_status: ReviewStatus

    @model_validator(mode="after")
    def _is_self_consistent(self) -> Self:
        for name, keys in (
            ("allowed_actions", self.allowed_actions),
            ("escalation_codes", self.escalation_codes),
            ("required_evidence_ids", self.required_evidence_ids),
            ("expected_missing", [m.requirement_id for m in self.expected_missing]),
            ("expected_conflicts", [frozenset(c.refs) for c in self.expected_conflicts]),
            ("required_tools", self.required_tools),
            (
                "expected_numeric_fields",
                [(n.source_id, n.field) for n in self.expected_numeric_fields],
            ),
            ("critical_flags", self.critical_flags),
            ("rationale", [step.statement for step in self.rationale]),
        ):
            # A repeated item would inflate an evaluation denominator.
            if len(set(keys)) != len(keys):
                raise ValueError(f"duplicate entry in {name}")
        if RUN_FAILURE_CODES & set(self.escalation_codes):
            raise ValueError("a label describes the case, so it cannot expect a run failure")
        fallback = EscalationCode.NO_APPLICABLE_DECISION_RULE
        if fallback in self.escalation_codes and len(self.escalation_codes) > 1:
            raise ValueError(f"{fallback} cannot stand beside a specific code")
        escalates = self.expected_action is RecommendedAction.ESCALATE
        if self.expected_action not in self.allowed_actions:
            raise ValueError("expected_action must be one of allowed_actions")
        if escalates != bool(self.escalation_codes):
            raise ValueError("escalation_codes are required for ESCALATE and only for ESCALATE")
        if escalates != (CriticalFlag.MANDATORY_ESCALATION in self.critical_flags):
            raise ValueError("MANDATORY_ESCALATION must be set exactly when ESCALATE is expected")
        if escalates and self.allowed_actions != (RecommendedAction.ESCALATE,):
            raise ValueError("a mandatory escalation cannot allow another action")
        for code, listed in (
            (EscalationCode.MISSING_CRITICAL_EVIDENCE, self.expected_missing),
            (EscalationCode.CONFLICTING_EVIDENCE, self.expected_conflicts),
        ):
            if (code in self.escalation_codes) != bool(listed):
                raise ValueError(f"{code} must be set exactly when its details are listed")
        return self


class LabelFile(Model):
    labels: tuple[EvaluationExample, ...]


def load_labels(
    path: Path = PILOT_LABELS_FILE, split: Split = Split.PILOT_DEVELOPMENT
) -> dict[str, EvaluationExample]:
    """Load one label file and refuse labels that belong to another split."""
    try:
        labels = LabelFile.model_validate_json(read_text(path)).labels
    except ValidationError as exc:
        raise DataError(f"{path.name}: invalid labels\n{describe(exc)}") from exc
    repeated = [c for c, count in Counter(label.case_id for label in labels).items() if count > 1]
    if repeated:
        raise DataError(f"{path.name}: more than one label for {', '.join(repeated)}")
    for label in labels:
        if label.split is not split:
            raise DataError(f"{label.case_id}: split is {label.split}, expected {split}")
    return {label.case_id: label for label in labels}


def load_dataset_labels(dataset: str) -> dict[str, EvaluationExample]:
    return load_labels(LABELS_DIR / f"{dataset}.json", DATASET_SPLITS[dataset])


def check_labels(
    labels: dict[str, EvaluationExample],
    bundles: dict[str, CaseBundle],
    policies: tuple[PolicyCard, ...],
) -> None:
    """Check labels against cases and policy: coverage, scope and references.

    This verifies that a label is well founded on existing sources. It does not,
    and must not, decide whether the expected action is right.
    """
    if labels.keys() != bundles.keys():
        raise DataError(f"cases and labels differ: {sorted(labels.keys() ^ bundles.keys())}")
    cards = {card.category: card for card in policies}

    for case_id, label in labels.items():
        bundle = bundles[case_id]
        if label.tenant_id != bundle.dispute.tenant_id:
            raise DataError(f"{case_id}: label belongs to another tenant")
        category = bundle.dispute.category
        card = cards.get(category)
        if card is None and category in set(SupportedCategory):
            raise DataError(f"{case_id}: no policy card for {category}")
        # Without a card, escalation for that reason is the only defensible label.
        requirements = {r.requirement_id for r in card.required_evidence} if card else set()
        codes = (
            {t.code for t in card.escalation_triggers}
            if card
            else {EscalationCode.UNSUPPORTED_CATEGORY}
        )
        if card is None and not label.escalation_codes:
            raise DataError(f"{case_id}: an unsupported category must be escalated")
        for item in label.expected_missing:
            if item.requirement_id not in requirements:
                raise DataError(f"{case_id}: unknown requirement {item.requirement_id}")
        unknown = set(label.escalation_codes) - codes
        if unknown:
            source = card.policy_id if card else f"unsupported category {category}"
            raise DataError(f"{case_id}: codes not in {source}: {sorted(unknown)}")

        for conflict in label.expected_conflicts:
            if len({ref.target() for ref in conflict.refs}) != len(conflict.refs):
                raise DataError(f"{case_id}: a conflict cites the same source twice")

        records = bundle.records()
        for source_id in label.required_evidence_ids:
            if source_id not in records:
                raise DataError(f"{source_id} does not resolve in {case_id}")
        for step in (*label.rationale, *label.expected_conflicts):
            for ref in step.refs:
                if ref.lines is not None and ref.quote is None:
                    raise DataError(f"{case_id}: {ref.source_id} {ref.lines} needs a quote")
                resolve_ref(bundle, ref)
        for number in label.expected_numeric_fields:
            actual = resolve_ref(
                bundle, EvidenceRef(source_id=number.source_id, field=number.field)
            )
            if actual != str(number.value):
                raise DataError(f"{case_id}: {number.source_id}.{number.field} is {actual}")
