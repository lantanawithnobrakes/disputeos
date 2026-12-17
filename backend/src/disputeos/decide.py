"""Apply the precedence of a policy card to an evidence ledger.

The same ledger always gives the same action. The model contributes assessments and
may report further reasons to escalate. It can never remove a reason.
"""

from disputeos.ledger import (
    AssessmentOrigin,
    AssessmentStatus,
    DecisionOrigin,
    Ledger,
    PolicyDecision,
    Trigger,
)
from disputeos.schemas import EscalationCode, PolicyCard, RecommendedAction

SATISFIED, MISSING, CONTRADICTED, AMBIGUOUS, UNEVALUATED = AssessmentStatus
_ACCEPT, _DEFEND = RecommendedAction.RECOMMEND_ACCEPT, RecommendedAction.PREPARE_DEFENSE


def _origin(*origins: AssessmentOrigin) -> AssessmentOrigin:
    by_model = AssessmentOrigin.LLM in origins
    return AssessmentOrigin.LLM if by_model else AssessmentOrigin.DETERMINISTIC


def _apply(
    card: PolicyCard, ledger: Ledger, reported: tuple[Trigger, ...]
) -> tuple[RecommendedAction | None, list[Trigger], list[str], list[str]]:
    """Action, triggers, missing and unresolved requirements. No action means undecided."""
    entries = {
        action: [
            ledger.entry(r.requirement_id) for r in card.required_evidence if action in r.supports
        ]
        for action in (_ACCEPT, _DEFEND)
    }
    # One contradicted requirement rules an action out, so its other gaps do not matter.
    still_open = {
        action: rows
        for action, rows in entries.items()
        if all(e.status is not CONTRADICTED for e in rows)
    }
    material = list({e.requirement_id: e for rows in still_open.values() for e in rows}.values())
    unresolved = [e.requirement_id for e in material if e.status is UNEVALUATED]
    complete = [a for a, rows in still_open.items() if all(e.status is SATISFIED for e in rows)]

    triggers = [*ledger.triggers, *reported]
    triggers += [
        Trigger(
            code=e.ambiguity,
            origin=e.origin,
            evidence_refs=e.evidence_refs,
            explanation=e.explanation,
        )
        for e in material
        if e.status is AMBIGUOUS
    ]
    # Evidence is missing only if no action could be complete however the ambiguous and
    # unassessed requirements turned out.
    gaps = [e for e in material if e.status is MISSING]
    if any(all(e.status is not MISSING for e in rows) for rows in still_open.values()):
        gaps = [e for e in gaps if e.is_dispute]  # An unreliable record always counts.
    undecided = any(
        any(e.status is UNEVALUATED for e in rows)
        and all(e.status in (SATISFIED, UNEVALUATED) for e in rows)
        for rows in still_open.values()
    )
    if undecided and not triggers and not any(e.is_dispute for e in gaps):
        return None, [], [], unresolved
    if gaps:
        triggers.append(
            Trigger(
                code=EscalationCode.MISSING_CRITICAL_EVIDENCE,
                origin=_origin(*(e.origin for e in gaps)),
                evidence_refs=(),
                explanation=f"No qualifying evidence: {', '.join(e.requirement_id for e in gaps)}.",
            )
        )
    if not triggers and len(complete) == 1:
        return complete[0], [], [], unresolved
    if not triggers:
        triggers.append(
            Trigger(
                code=EscalationCode.NO_APPLICABLE_DECISION_RULE,
                origin=_origin(*(e.origin for rows in entries.values() for e in rows)),
                evidence_refs=(),
                explanation="Both or neither requirement set is met, and nothing else explains it.",
            )
        )
    return RecommendedAction.ESCALATE, triggers, [e.requirement_id for e in gaps], unresolved


def decide(
    card: PolicyCard,
    established: Ledger,
    ledger: Ledger,
    reported: tuple[Trigger, ...] = (),
    model_action: RecommendedAction | None = None,
) -> PolicyDecision | tuple[str, ...]:
    """The policy decision, or the requirements that must be assessed before there is one.

    ``established`` is the ledger before the model added anything. If it already gives
    the same action, the decision counts as deterministic.
    """
    action, triggers, missing, unresolved = _apply(card, ledger, reported)
    if action is None:
        return tuple(unresolved)
    alone = _apply(card, established, ())[0]
    return PolicyDecision(
        action=action,
        origin=DecisionOrigin.DETERMINISTIC if alone is action else DecisionOrigin.HYBRID,
        triggers=tuple(triggers),
        missing=tuple(missing),
        unresolved=tuple(unresolved),
        model_action=model_action,
    )
