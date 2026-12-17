"""Variant C: code assesses the structured records, a model reads the documents.

It uses the loop, limits, gates and answer checks of Variant B and adds three things:

1. Before the loop, code fills an evidence ledger from the structured records.
2. The model answers the open requirements with ``record_assessment``.
3. After its answer, code applies the policy precedence to the ledger.

The model can add an assessment, dispute a settled one or report another reason to
escalate. It cannot replace an established fact. A recommendation stands only if the
model and the policy decision agree on it.
"""

import time
from collections.abc import Callable
from typing import Literal

from pydantic import Field, ValidationError

from disputeos.assess import assess
from disputeos.budget import Budget
from disputeos.decide import decide
from disputeos.ledger import (
    SETTLED,
    AmbiguityCode,
    AssessmentOrigin,
    AssessmentStatus,
    Ledger,
    LedgerEntry,
    PolicyDecision,
    Trigger,
)
from disputeos.llm import LLMClient
from disputeos.loader import describe
from disputeos.prompt import build_agent_prompt
from disputeos.results import Claim, MissingItem, ModelAnalysis, PolicyRef
from disputeos.runs import AgentRun, RunClock, check_prompt_version, finish
from disputeos.safety import check_analysis, check_assessment, escalation_gate
from disputeos.schemas import (
    CasePacket,
    EscalationCode,
    EvidenceRef,
    Identifier,
    Model,
    PolicyCard,
    RecommendedAction,
    Text,
)
from disputeos.tools import TOOLS, Tool, ToolBox, ToolRefusal, tool_specs
from disputeos.trace import Tracer
from disputeos.variant_b import AgentLimits, drive, unread

# These two follow from the ledger, so the model's word is not taken for them.
_DERIVED = {
    EscalationCode.MISSING_CRITICAL_EVIDENCE,
    EscalationCode.NO_APPLICABLE_DECISION_RULE,
}


class HybridConfig(AgentLimits):
    variant_id: Literal["C"]


class AssessmentArguments(Model):
    requirement_id: Identifier = Field(description="A requirement ID of the policy card.")
    status: Literal[
        AssessmentStatus.SATISFIED,
        AssessmentStatus.MISSING,
        AssessmentStatus.CONTRADICTED,
        AssessmentStatus.AMBIGUOUS,
    ]
    evidence_refs: tuple[EvidenceRef, ...] = Field(
        description="Sources you have read. Optional only for an open requirement that is MISSING."
    )
    explanation: Text = Field(description="One short sentence.")
    ambiguity: AmbiguityCode | None = Field(None, description="Required for AMBIGUOUS only.")


class HybridToolBox(ToolBox):
    """The read-only tools of Variant B plus one that writes to the ledger of this run."""

    def __init__(self, packet: CasePacket, established: Ledger | None) -> None:
        super().__init__(packet)
        self._packet = packet
        self.established = self.ledger = established
        self.changes: list[tuple[LedgerEntry, AssessmentStatus]] = []  # Not yet traced.
        record = Tool(
            "Record your assessment of one policy requirement. It changes only the working notes "
            "of this analysis. A later call for the same requirement replaces your earlier one.",
            AssessmentArguments,
            self._record,
            "requirement_id",
            "ASSESSMENT_RECORDED",
        )
        self.tools = {**TOOLS, "record_assessment": record}

    def _record(self, _: dict, given: AssessmentArguments) -> dict:
        before = self.established.entry(given.requirement_id)
        if before is None:
            raise ToolRefusal("unknown requirement; use an ID from the assessment")
        known = self._packet.case.records()
        problems = [
            f"{ref.source_id} was cited but never read"
            for ref in given.evidence_refs
            if ref.source_id in known and ref.source_id not in self.retrieved
        ]
        problems += check_assessment(self._packet, given.explanation, given.evidence_refs)
        if problems:
            raise ToolRefusal("; ".join(problems))
        try:
            entry = LedgerEntry(
                requirement_id=given.requirement_id,
                policy_version=before.policy_version,
                status=given.status,
                origin=AssessmentOrigin.LLM,
                evidence_refs=given.evidence_refs,
                explanation=given.explanation,
                ambiguity=given.ambiguity,
                replaces=before,
            )
        except ValidationError as exc:
            note = f"structured records say {before.status}. " if before.status in SETTLED else ""
            raise ToolRefusal(note + describe(exc).strip()) from exc
        self.changes.append((entry, self.ledger.entry(given.requirement_id).status))
        self.ledger = self.ledger.with_entry(entry)
        return {"recorded": {"requirement_id": given.requirement_id, "status": given.status}}


def _reported(analysis: ModelAnalysis) -> tuple[Trigger, ...]:
    """Reasons to escalate that the model adds. They can only make the outcome safer."""
    codes = [code for code in analysis.reason_codes if code not in _DERIVED]
    conflict = EscalationCode.CONFLICTING_EVIDENCE
    if analysis.contradictions and conflict not in codes:
        codes.append(conflict)
    refs = {conflict: tuple(r for c in analysis.contradictions for r in c.evidence_refs)}
    return tuple(
        Trigger(
            code=code,
            origin=AssessmentOrigin.LLM,
            evidence_refs=refs.get(code, ()),
            explanation="Reported in the model's answer.",
        )
        for code in codes
    )


class _Judge:
    """Checks the model's answer against the ledger and combines the two."""

    def __init__(self, packet: CasePacket, box: HybridToolBox) -> None:
        self.packet, self.box = packet, box
        self.decision: PolicyDecision | None = None
        self.combined: ModelAnalysis | None = None

    def __call__(self, analysis: ModelAnalysis) -> tuple[str, ...]:
        (card,) = self.packet.policy_cards
        box, answer = self.box, analysis.recommended_action
        issues = unread(self.packet, box, analysis)
        decision = decide(card, box.established, box.ledger, _reported(analysis), answer)
        if isinstance(decision, tuple):
            return (*issues, f"not assessed, but needed for a decision: {', '.join(decision)}")
        self.decision = decision
        if decision.action not in (RecommendedAction.ESCALATE, answer):
            # Neither side is trusted over the other when only one of them would act.
            return (*issues, f"the answer is {answer}, but the ledger gives {decision.action}")
        self.combined = _combine(card, analysis, decision)
        # What is delivered passes the same checks as the model's own text.
        return (*issues, *check_analysis(self.packet, self.combined))


def _combine(
    card: PolicyCard, analysis: ModelAnalysis, decision: PolicyDecision
) -> ModelAnalysis:
    """The model's text with the action, the codes and the gaps of the policy decision."""
    if decision.action is not RecommendedAction.ESCALATE:
        return analysis
    reported = _reported(analysis)  # Already in the model's own claims and contradictions.
    claims = [
        Claim(
            statement=t.explanation,
            evidence_refs=t.evidence_refs,
            policy_refs=(PolicyRef(policy_id=card.policy_id, item=t.code),),
        )
        for t in decision.triggers
        if t.evidence_refs and t not in reported
    ]
    notes = {item.requirement_id: item.note for item in analysis.missing_evidence}
    default = "No qualifying evidence was found for this requirement."
    steps = list(analysis.next_actions)
    if decision.action is not analysis.recommended_action:
        steps.append(
            f"The model recommended {analysis.recommended_action}, but the policy requires "
            "ESCALATE. Check the evidence ledger."
        )
    if decision.unresolved:
        steps.append(f"Not assessed in this run: {', '.join(decision.unresolved)}.")
    return ModelAnalysis(
        case_id=analysis.case_id,
        recommended_action=decision.action,
        reason_codes=decision.codes,
        claims=(*claims, *analysis.claims),
        contradictions=analysis.contradictions,
        missing_evidence=tuple(
            MissingItem(requirement_id=r, note=notes.get(r, default)) for r in decision.missing
        ),
        next_actions=tuple(steps),
        draft_response=None,
    )


def _context(ledger: Ledger | None) -> dict:
    """The ledger as the model sees it at the start."""
    if ledger is None:
        return {}
    data = ledger.model_dump(mode="json", exclude_none=True)
    hidden = {"origin", "policy_version"}
    return {
        "entries": [{k: v for k, v in e.items() if k not in hidden} for e in data["entries"]],
        "triggers": [{k: v for k, v in t.items() if k not in hidden} for t in data["triggers"]],
    }


def run_variant_c(
    packet: CasePacket,
    client: LLMClient,
    config: HybridConfig,
    *,
    experiment_id: str,
    dataset: str,
    sleep: Callable[[float], None] = time.sleep,
    budget: Budget | None = None,
) -> AgentRun:
    """Analyse one case. Model, tool and provider problems never raise; they escalate."""
    check_prompt_version(config)
    clock = RunClock()
    tracer = Tracer(clock.run_id, clock.start)
    established = None
    if escalation_gate(packet) is None:  # Otherwise the loop stops at the same gate.
        start = time.monotonic()
        established = assess(packet)
        duration = round((time.monotonic() - start) * 1000)
        tracer.assessment(None, established.entries, {}, established.triggers, duration)
    box = HybridToolBox(packet, established)
    judge = _Judge(packet, box)

    def trace_changes(parent: str) -> None:
        for entry, before in box.changes:
            tracer.assessment(parent, (entry,), {entry.requirement_id: before})
        box.changes.clear()

    limits = {"max_turns": config.max_turns, "max_tool_calls": config.max_tool_calls}
    prompt = build_agent_prompt(packet, tool_specs(box.tools), limits, _context(established))
    outcome = drive(
        packet,
        client,
        prompt,
        config,
        clock,
        tracer,
        sleep,
        budget,
        box,
        check=judge,
        after_tool=trace_changes,
    )
    outcome.ledger, outcome.decision = box.ledger, judge.decision
    if outcome.decision is not None:
        before = {e.requirement_id: e.status for e in established.entries}
        tracer.decision(outcome.decision, box.ledger.entries, before)
    if outcome.analysis is not None:
        outcome.analysis = judge.combined
    return finish(packet, client, config, prompt, outcome, clock, tracer, experiment_id, dataset)
