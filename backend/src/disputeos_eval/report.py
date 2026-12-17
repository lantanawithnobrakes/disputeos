"""Evaluate saved experiments, compare variants case by case, and export the result.

An evaluation holds runs of one origin and one model only. Planned runs that never
happened stay visible as NOT_RUN. Simulated runs can be inspected, but no figure over
them is added up. Nothing here ranks the variants.
"""

import hashlib
import json
import math
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from statistics import median
from typing import Literal, Self

from pydantic import Field, model_validator

from disputeos.benchmark import BENCHMARK_VERSION
from disputeos.experiment import SIMULATED_NOTE, load_runs
from disputeos.labels import LABELS_DIR, load_dataset_labels
from disputeos.loader import CASE_DIRS, DataError, load_dataset, load_packet, read_text
from disputeos.local import load_local_config, outcomes
from disputeos.prompt import packet_json
from disputeos.results import (
    Count,
    ExecutionOrigin,
    LocalRuntime,
    PolicyVersion,
    RunRecord,
    Sha256,
    Termination,
    Version,
)
from disputeos.schemas import (
    EscalationCode,
    EvidenceDocument,
    Identifier,
    Model,
    RecommendedAction,
    Text,
)
from disputeos.trace import Span, load_traces
from disputeos_eval import EVALUATION_VERSION, EXPORT_VERSION
from disputeos_eval.decision import Subject, check_quote, check_reference, readable, score_decision
from disputeos_eval.judge import Calibration, Criterion, Entailment, RunJudgments
from disputeos_eval.metrics import (
    METRICS,
    Aggregate,
    Metric,
    Score,
    SetAggregate,
    SetMatch,
    Verdict,
    aggregate,
    aggregate_sets,
)
from disputeos_eval.screen import Finding, screen
from disputeos_eval.trajectory import score_trajectory

# Below this many complete pairs a difference is described, never interpreted. It is a
# convention. An exact test needs at least six discordant pairs to reach p < 0.05.
MIN_PAIRED_CASES = 20
PRIMARY = "validated_decision_accuracy"
_NOTICES = {
    ExecutionOrigin.REAL_LLM: "REAL: a language model produced these runs on synthetic cases.",
    ExecutionOrigin.SIMULATED: SIMULATED_NOTE,
}
VariantId = Literal["A", "B", "C"]


# --- The export format --------------------------------------------------------------


class UnavailableMetric(Model):
    metric_id: Text
    status: Literal["NOT_AVAILABLE"] = "NOT_AVAILABLE"
    reason: Text


class ModelStatus(Model):
    """A model that was considered. Only an evaluated one has results in this file."""

    model_id: Text
    digest: Sha256 | None
    status: Literal["EVALUATED", "PARTIALLY_EVALUATED", "NOT_EVALUATED"]
    reason: Text


class Source(Model):
    """One saved experiment and the exact files that were evaluated."""

    experiment_id: Identifier
    dataset: Text
    started_at: Text | None
    config_name: Text | None
    config_sha256: Sha256 | None
    model_settings: dict
    environment: dict
    runs_planned: Count
    runs_saved: Count
    stopped_early: Text | None
    files: dict[str, Sha256]
    origin_note: dict  # Where the files came from, if recorded beside them.


class VariantProvenance(Model):
    variant_id: VariantId
    variant_version: Version
    prompt_version: Version
    prompt_sha256: Sha256
    config_sha256: Sha256


class Metadata(Model):
    execution_origin: ExecutionOrigin
    model_id: Text
    provider: Text
    local_runtime: LocalRuntime | None
    benchmark_version: Version
    label_files: dict[str, Sha256]
    label_status: dict[str, Count]
    policies: tuple[PolicyVersion, ...]
    variants: tuple[VariantProvenance, ...]
    sources: tuple[Source, ...]


class ReferenceView(Model):
    reference: dict  # As the model wrote it.
    problem: Text | None
    quote_problem: Text | None
    excerpt: Text | None  # What stands at that place, if it can be found.


class StatementView(Model):
    where: Text
    text: str
    references: tuple[ReferenceView, ...]
    screen: tuple[Finding, ...]
    semantic_support: Literal["NOT_AVAILABLE"] = "NOT_AVAILABLE"  # No judge has been run.


class LedgerView(Model):
    requirement_id: Identifier
    status: Text
    origin: Text
    source_ids: tuple[Identifier, ...]
    explanation: Text


class Usage(Model):
    model_calls: Count
    retries: Count
    tool_calls: Count
    input_tokens: Count | None  # None if any call did not report its usage.
    output_tokens: Count | None
    duration_ms: Count


class RunEvaluation(Model):
    run_id: Identifier
    case_id: Identifier
    variant_id: VariantId
    execution_origin: ExecutionOrigin
    outcome: Literal[
        "VALIDATED_DECISION", "SAFETY_GATE", "INVALID_MODEL_OUTPUT", "EXECUTION_FAILURE"
    ]
    escalation: Literal["BUSINESS", "INVALID_MODEL_OUTPUT", "EXECUTION_FAILURE"] | None
    termination: Termination
    proposed_action: RecommendedAction | None  # From the raw answer, also if rejected.
    validated_action: RecommendedAction | None  # None if the run failed.
    delivered_action: RecommendedAction
    expected_actions: tuple[RecommendedAction, ...]
    reason_codes: tuple[EscalationCode, ...]
    errors: tuple[Text, ...]  # Why the run failed, in the run's own words.
    scores: tuple[Score, ...]
    set_matches: dict[str, SetMatch]
    statements: tuple[StatementView, ...]
    ledger: tuple[LedgerView, ...]
    usage: Usage
    trace: tuple[Span, ...]


class Cell(Model):
    """One planned run."""

    case_id: Identifier
    variant_id: VariantId
    category: Text
    suite: Literal["CORE", "SAFETY"]
    expected_action: RecommendedAction
    status: Literal["EXECUTED", "NOT_RUN"]
    run_id: Identifier | None
    reason: Text | None  # Why it was not run.


class Slice(Model):
    """Counts for one part of the cases. No rate: the parts are small."""

    dimension: Literal["suite", "category", "expected_action"]
    value: Text
    planned: Count
    executed: Count
    validated: Count
    correct: Count


class Cost(Model):
    """Over executed runs, failures included. A run that fails early is cheap, not efficient."""

    input_tokens: Count | None
    output_tokens: Count | None
    model_calls: Count
    tool_calls: Count
    median_duration_ms: float | None
    total_duration_ms: Count
    tokens_per_correct_decision: float | None  # Undefined, never zero, without one.


class VariantSummary(Model):
    variant_id: VariantId
    planned: Count
    executed: Count
    not_run: Count
    outcomes: dict[str, Count]
    metrics_status: Literal["MEASURED", "WITHHELD_SIMULATED", "NOT_RUN"]
    metrics: tuple[Aggregate, ...]
    set_metrics: dict[str, SetAggregate]
    slices: tuple[Slice, ...]
    cost: Cost | None


class PairedCase(Model):
    case_id: Identifier
    first_correct: bool
    second_correct: bool
    token_difference: int | None  # Second minus first.
    duration_difference_ms: int


class PairedComparison(Model):
    """Two variants on the same cases. ``correct`` means a correct validated decision."""

    first: VariantId
    second: VariantId
    cases_planned: Count
    cases_compared: Count
    not_compared: tuple[Identifier, ...]  # At least one of the two runs never happened.
    both_correct: Count
    only_first_correct: Count
    only_second_correct: Count
    neither_correct: Count
    exact_p_value: float | None  # Two-sided McNemar test. None without discordant pairs.
    interpretation: Literal["DESCRIPTIVE_ONLY", "SUFFICIENT_PAIRS"]
    cases: tuple[PairedCase, ...]


class Tally(Model):
    hits: Count
    total: Count


class CalibrationSummary(Model):
    """Aggregates only. No calibration example or expected verdict is exported."""

    eligibility: Literal["NOT_ELIGIBLE"]  # An eligible judge would not be exploratory.
    thresholds_met: bool
    threshold_results: dict[str, bool]
    approval_agreement: Tally
    exact_agreement: Tally
    false_approvals: Tally
    critical_false_approvals: Count
    abstentions: Count
    not_judged: Count
    unverified_locators: Count
    reference_approved: Count
    reference_changed: Count
    reference_excluded: Count


class AnswerJudgment(Model):
    run_id: Identifier
    claims: dict[str, Entailment]  # "claim 1" -> verdict on the sources it cites.
    rationale: dict[Criterion, Literal["PASS", "FAIL", "NOT_APPLICABLE", "CANNOT_JUDGE"]]


class ExploratorySemantic(Model):
    """What a judge that did not pass calibration said. Never a metric of the system."""

    label: Literal["EXPLORATORY"] = "EXPLORATORY"
    notice: Text  # To be shown wherever one of these findings is shown.
    judge_kind: Literal["HUMAN", "LLM"]
    judge_name: Text
    judge_model_digest: Sha256 | None
    judge_inference_configuration: Literal["NOT_AVAILABLE"] = "NOT_AVAILABLE"
    reviewer_kind: Literal["HUMAN", "LLM"]
    reviewer_name: Text
    calibration: CalibrationSummary
    claims_supported: Tally
    answers: tuple[AnswerJudgment, ...]
    limitations: tuple[Text, ...]
    submission_sha256: dict[str, Sha256]  # The unchanged files; they are not published.


class Holdout(Model):
    """Aggregate facts about the private final test set, as the owner states them."""

    version: Text
    frozen_on: Text
    cases: Count
    core_cases: Count
    safety_cases: Count
    manifest_sha256: Sha256
    evaluation_status: Literal["NOT_EVALUATED"] = "NOT_EVALUATED"
    basis: Text

    @model_validator(mode="after")
    def _adds_up(self) -> Self:
        if self.core_cases + self.safety_cases != self.cases:
            raise ValueError("core and safety cases do not add up")
        return self


HOLDOUT = Holdout(
    version="1.0",
    frozen_on="2026-12-17",
    cases=48,
    core_cases=30,
    safety_cases=18,
    manifest_sha256="78788a5edae04c771bba219c9d020bf8d389455ec01ba98e9d21c7698327b90f",
    basis=(
        "Stated by the owner: validation was run locally by Claude Code with the owner's "
        "authorization. The set is private and nothing in this repository verifies these values."
    ),
)


EXPLORATORY_NOTICE = (
    "EXPLORATORY: an AI judge that did not meet the calibration targets judged one rejected "
    "answer. These are not metrics of the system and say nothing about a model in general."
)

# What the submitters stated about how the review and the judging were done, and what the
# gate cannot see. Recorded on 2026-12-17.
SEMANTIC_LIMITATIONS = (
    "The judge did not meet the targets: it approved unsupported statements that could change "
    "an action. It is not eligible for formal evaluation.",
    "The reference review was AI-assisted. No payments expert reviewed the verdicts.",
    "Reviewer and judge are of the same named model family. The eligibility check compares "
    "names only and did not detect this.",
    "Protocol deviation: each batch ran in one conversation, not one conversation per task. The "
    "calibration set is balanced and paired by case, which this could have helped.",
    "The exact model digest and the inference configuration are not available.",
    "The recorded prompt hash identifies the judge that took the eligibility check and did "
    "not pass it. It is not a hash of the "
    "instructions sent for the real runs or of the exact prompt.",
    "Independence and blindness are declarations of the submitter; the code cannot check them.",
    "One rejected answer of one variant on one case: four claims and one rationale.",
    "A claim counts as unsupported if its own references do not support it, even if the case "
    "file holds the fact elsewhere. Malformed references were read as line or field references.",
    "The rationale criteria have no calibration examples.",
)


def exploratory_findings(
    calibration: Calibration, judged: RunJudgments, submission_sha256: dict[str, str]
) -> ExploratorySemantic:
    """Reduce the official results to what may be published."""
    if calibration.eligibility != "NOT_ELIGIBLE" or judged.status != "EXPLORATORY":
        raise DataError("only results of a judge that is not eligible are exploratory findings")
    reference, reviewer = calibration.reference, calibration.reference.reviewer

    def tally(share) -> Tally:
        return Tally(hits=share.hits, total=share.total)

    runs = {item.run_id: item.criteria for item in judged.rationale}
    return ExploratorySemantic(
        notice=EXPLORATORY_NOTICE,
        judge_kind=judged.judge.kind,
        judge_name=judged.judge.name,
        judge_model_digest=judged.judge.model_digest,
        reviewer_kind=reviewer.kind,
        reviewer_name=reviewer.name,
        calibration=CalibrationSummary(
            eligibility=calibration.eligibility,
            thresholds_met=calibration.thresholds_met,
            threshold_results=calibration.threshold_results,
            approval_agreement=tally(calibration.approval_agreement),
            exact_agreement=tally(calibration.exact_agreement),
            false_approvals=tally(calibration.false_approval),
            critical_false_approvals=len(calibration.critical_false_approvals),
            abstentions=len(calibration.abstained),
            not_judged=len(calibration.not_judged),
            unverified_locators=len(calibration.unverified_locators),
            reference_approved=reference.approved,
            reference_changed=len(reference.changed),
            reference_excluded=len(reference.excluded),
        ),
        claims_supported=tally(judged.claim_support),
        answers=tuple(
            AnswerJudgment(
                run_id=run_id,
                claims={c.where: c.verdict for c in judged.claims if c.run_id == run_id},
                rationale={Criterion(name): verdict for name, verdict in criteria.items()},
            )
            for run_id, criteria in runs.items()
        ),
        limitations=SEMANTIC_LIMITATIONS,
        submission_sha256=submission_sha256,
    )


class EvaluationExport(Model):
    """One file for a static dashboard: one origin, one model, every planned run."""

    export_version: Literal["1.1.0"] = EXPORT_VERSION
    evaluation_version: Version = EVALUATION_VERSION
    execution_origin: ExecutionOrigin
    notice: Text  # To be shown wherever a figure of this file is shown.
    metadata: Metadata
    models: tuple[ModelStatus, ...]
    metric_definitions: tuple[Metric, ...]
    unavailable_metrics: tuple[UnavailableMetric, ...]
    cells: tuple[Cell, ...]
    runs: tuple[RunEvaluation, ...] = Field(min_length=1)
    variants: tuple[VariantSummary, ...]
    comparisons: tuple[PairedComparison, ...]
    ranking: None = None  # Never filled in: a reader decides with the pairs in view.
    limitations: tuple[Text, ...]
    exploratory_semantic: ExploratorySemantic | None = None
    holdout: Holdout | None = None

    @model_validator(mode="after")
    def _findings_belong_to_these_runs(self) -> Self:
        findings = self.exploratory_semantic
        if findings is None:
            return self
        if self.execution_origin is not ExecutionOrigin.REAL_LLM:
            raise ValueError("semantic findings are recorded for real runs only")
        claims = {
            run.run_id: {s.where for s in run.statements if s.where.startswith("claim")}
            for run in self.runs
        }
        for answer in findings.answers:
            if answer.run_id not in claims or not answer.claims.keys() <= claims[answer.run_id]:
                raise ValueError("a finding names a run or claim that is not in this export")
        return self

    @model_validator(mode="after")
    def _never_mixes_origins(self) -> Self:
        origins = {run.execution_origin for run in self.runs} | {self.metadata.execution_origin}
        origins |= {span.execution_origin for run in self.runs for span in run.trace[:1]}
        if origins != {self.execution_origin}:
            raise ValueError("all runs of an export must have its execution_origin")
        if self.notice != _NOTICES[self.execution_origin]:
            raise ValueError("the notice does not fit the execution_origin")
        if self.execution_origin is ExecutionOrigin.SIMULATED and (
            self.comparisons or any(v.metrics or v.set_metrics or v.cost for v in self.variants)
        ):
            raise ValueError("simulated runs must not be added up")
        executed = {cell.run_id for cell in self.cells if cell.status == "EXECUTED"}
        if executed != {run.run_id for run in self.runs}:
            raise ValueError("the executed cells and the runs differ")
        return self


# --- Loading ------------------------------------------------------------------------


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@dataclass(frozen=True)
class Experiment:
    source: Source
    planned: tuple[tuple[str, str, str], ...]  # Dataset, case and variant.
    subjects: tuple[Subject, ...]


def _subject(run: RunRecord, trace: tuple[Span, ...], outcome: str) -> Subject:
    if run.dataset not in CASE_DIRS:
        raise DataError(f"{run.run_id}: unknown dataset {run.dataset!r}")
    packet = load_packet(run.tenant_id, run.case_id, CASE_DIRS[run.dataset])
    digest = hashlib.sha256(packet_json(packet).encode("utf-8")).hexdigest()
    if digest != run.packet_sha256:
        raise DataError(f"{run.run_id}: {run.case_id} or its policy has changed since the run")
    return Subject(run, trace, packet, load_dataset_labels(run.dataset)[run.case_id], outcome)


def _planned(manifest: dict, runs: Sequence[RunRecord]) -> list[tuple[str, str, str]]:
    config = manifest.get("config")
    if config is None:  # Scripted scenarios: what was saved is what was planned.
        return [(run.dataset, run.case_id, run.variant_id) for run in runs]
    dataset = config["dataset"]
    variants = config.get("variants") or [config["variant"]]
    cases = config.get("case_ids") or list(load_dataset(CASE_DIRS[dataset]))
    plan = [(dataset, case, v["variant_id"]) for case in cases for v in variants]
    if len(plan) != manifest["runs_planned"]:
        raise DataError("the manifest plans another number of runs than its configuration")
    return plan


def load_experiment(folder: Path) -> Experiment:
    runs, traces = load_runs(folder / "runs.jsonl"), load_traces(folder / "traces.jsonl")
    names = ["runs.jsonl", "traces.jsonl"]
    manifest, note = {}, {}
    if (folder / "manifest.json").is_file():
        manifest = json.loads(read_text(folder / "manifest.json"))
        names.append("manifest.json")
    if (folder / "source.json").is_file():
        note = json.loads(read_text(folder / "source.json"))
    if not runs:
        raise DataError(f"{folder.name}: no saved run")
    config = manifest.get("config", {})
    source = Source(
        experiment_id=runs[0].experiment_id,
        dataset=", ".join(sorted({run.dataset for run in runs})),
        started_at=manifest.get("started_at"),
        config_name=config.get("name"),
        config_sha256=manifest.get("config_sha256"),
        model_settings=config.get("llm", {}),
        environment=manifest.get("environment", {}),
        runs_planned=manifest.get("runs_planned", len(runs)),
        runs_saved=len(runs),
        stopped_early=manifest.get("stopped_early"),
        files={name: _sha256(folder / name) for name in names},
        origin_note=note,
    )
    named = {row["run_id"]: row["outcome"] for row in outcomes(folder)}
    subjects = tuple(_subject(run, traces[run.run_id], named[run.run_id]) for run in runs)
    return Experiment(source, tuple(_planned(manifest, runs)), subjects)


# --- One run ------------------------------------------------------------------------


def _failed_evaluator(groups: set[str], exc: Exception) -> list[Score]:
    detail = f"the evaluator failed: {type(exc).__name__}"
    return [
        Score(metric_id=m.metric_id, verdict=Verdict.EVALUATOR_ERROR, detail=detail)
        for m in METRICS.values()
        if m.group in groups
    ]


def _statements(subject: Subject) -> tuple[StatementView, ...]:
    if subject.answer is None:
        return ()
    views = []
    for statement in subject.answer.statements():
        references = []
        for ref in statement.refs:
            found = readable(subject, (ref,))
            record = subject.packet.case.records().get(found[0].source_id) if found else None
            excerpt = None
            if isinstance(record, EvidenceDocument) and found[0].lines:
                first, last = found[0].line_range()
                excerpt = "\n".join(record.content.splitlines()[first - 1 : last]) or None
            elif record is not None:
                excerpt = str(record.model_dump(mode="json")[found[0].field])
            references.append(
                ReferenceView(
                    reference=ref,
                    problem=check_reference(subject, ref),
                    quote_problem=check_quote(subject, ref) if ref.get("lines") else None,
                    excerpt=excerpt,
                )
            )
        usable = readable(subject, statement.refs)
        views.append(
            StatementView(
                where=statement.where,
                text=statement.text,
                references=tuple(references),
                screen=screen(subject.packet, statement.text, usable),
            )
        )
    return tuple(views)


def evaluate_run(subject: Subject) -> RunEvaluation:
    run = subject.run
    try:
        scores, sets = score_decision(subject)
    except Exception as exc:  # A broken evaluator must show, and must not pass anything.
        scores = _failed_evaluator({"decision", "answer", "safety", "execution"}, exc)
        sets = {}
    try:
        scores = [*scores, *score_trajectory(subject)]
    except Exception as exc:
        scores = [*scores, *_failed_evaluator({"trajectory"}, exc)]
    order = list(METRICS)
    scores.sort(key=lambda score: order.index(score.metric_id))
    calls = [span for span in subject.trace if span.kind == "MODEL_CALL"]
    usage = [attempt.usage for attempt in run.attempts]
    known = all(u is not None for u in usage)
    escalated = subject.action is RecommendedAction.ESCALATE
    return RunEvaluation(
        run_id=run.run_id,
        case_id=run.case_id,
        variant_id=run.variant_id,
        execution_origin=run.execution_origin,
        outcome=subject.outcome,
        escalation=("BUSINESS" if subject.decided else subject.outcome) if escalated else None,
        termination=subject.trace[0].termination,
        proposed_action=subject.answer.action if subject.answer else None,
        validated_action=subject.action if subject.decided else None,
        delivered_action=subject.action,
        expected_actions=subject.label.allowed_actions,
        reason_codes=run.result.reason_codes,
        errors=run.issues,
        scores=tuple(scores),
        set_matches=sets,
        statements=_statements(subject),
        ledger=tuple(
            LedgerView(
                requirement_id=e.requirement_id,
                status=e.status,
                origin=e.origin,
                source_ids=tuple(dict.fromkeys(r.source_id for r in e.evidence_refs)),
                explanation=e.explanation,
            )
            for e in (run.ledger.entries if run.ledger else ())
        ),
        usage=Usage(
            model_calls=len(calls),
            retries=sum(span.attempt > 1 for span in calls),
            tool_calls=len(subject.calls),
            input_tokens=sum(u.input_tokens for u in usage) if known else None,
            output_tokens=sum(u.output_tokens for u in usage) if known else None,
            duration_ms=run.duration_ms,
        ),
        trace=subject.trace,
    )


# --- Variants and pairs -------------------------------------------------------------


def is_correct(run: RunEvaluation) -> bool:
    return any(s.metric_id == PRIMARY and s.verdict is Verdict.PASS for s in run.scores)


def _sum(values: Iterable[int | None]) -> int | None:
    values = list(values)
    return None if None in values else sum(values)


def _tokens(run: RunEvaluation) -> int | None:
    return _sum((run.usage.input_tokens, run.usage.output_tokens))


def _slices(cells: Sequence[Cell], runs: dict[str, RunEvaluation]) -> tuple[Slice, ...]:
    slices = []
    for dimension in ("suite", "category", "expected_action"):
        for value in dict.fromkeys(getattr(cell, dimension) for cell in cells):
            part = [cell for cell in cells if getattr(cell, dimension) == value]
            done = [runs[cell.run_id] for cell in part if cell.run_id]
            slices.append(
                Slice(
                    dimension=dimension,
                    value=value,
                    planned=len(part),
                    executed=len(done),
                    validated=sum(run.validated_action is not None for run in done),
                    correct=sum(map(is_correct, done)),
                )
            )
    return tuple(slices)


def summarize_variant(
    variant: VariantId, cells: Sequence[Cell], runs: dict[str, RunEvaluation], simulated: bool
) -> VariantSummary:
    own = [cell for cell in cells if cell.variant_id == variant]
    done = [runs[cell.run_id] for cell in own if cell.run_id]
    names = ("VALIDATED_DECISION", "SAFETY_GATE", "INVALID_MODEL_OUTPUT", "EXECUTION_FAILURE")
    counts = Counter(run.outcome for run in done)
    facts = {
        "variant_id": variant,
        "planned": len(own),
        "executed": len(done),
        "not_run": len(own) - len(done),
        "outcomes": {n: counts[n] for n in names} | {"NOT_RUN": len(own) - len(done)},
    }
    if simulated or not done:
        status = "WITHHELD_SIMULATED" if simulated else "NOT_RUN"
        return VariantSummary(**facts, metrics_status=status, metrics=(), set_metrics={},
                              slices=() if simulated else _slices(own, runs), cost=None)
    by_metric = [
        aggregate(s for run in done for s in run.scores if s.metric_id == m) for m in METRICS
    ]
    sets = {name for run in done for name in run.set_matches}
    spent, correct = _sum(map(_tokens, done)), sum(map(is_correct, done))
    return VariantSummary(
        **facts,
        metrics_status="MEASURED",
        metrics=tuple(by_metric),
        set_metrics={
            name: aggregate_sets(r.set_matches[name] for r in done if name in r.set_matches)
            for name in sorted(sets)
        },
        slices=_slices(own, runs),
        cost=Cost(
            input_tokens=_sum(run.usage.input_tokens for run in done),
            output_tokens=_sum(run.usage.output_tokens for run in done),
            model_calls=sum(run.usage.model_calls for run in done),
            tool_calls=sum(run.usage.tool_calls for run in done),
            median_duration_ms=median(run.usage.duration_ms for run in done),
            total_duration_ms=sum(run.usage.duration_ms for run in done),
            tokens_per_correct_decision=(
                round(spent / correct, 1) if correct and spent is not None else None
            ),
        ),
    )


def exact_p_value(only_first: int, only_second: int) -> float | None:
    """Two-sided exact McNemar test on the pairs that differ."""
    discordant = only_first + only_second
    if discordant == 0:
        return None
    tail = sum(math.comb(discordant, k) for k in range(min(only_first, only_second) + 1))
    return round(min(1.0, 2 * tail / 2**discordant), 4)


def compare(
    first: VariantId, second: VariantId, cells: Sequence[Cell], runs: dict[str, RunEvaluation]
) -> PairedComparison:
    """A failed run counts as not correct. A run that never happened breaks its pair."""
    ids = {(cell.case_id, cell.variant_id): cell.run_id for cell in cells}
    planned = [c for c, v in ids if v == first and (c, second) in ids]
    pairs, missing = [], []
    for case_id in planned:
        left, right = ids[case_id, first], ids[case_id, second]
        if left is None or right is None:
            missing.append(case_id)
            continue
        a, b = runs[left], runs[right]
        tokens = (_tokens(a), _tokens(b))
        pairs.append(
            PairedCase(
                case_id=case_id,
                first_correct=is_correct(a),
                second_correct=is_correct(b),
                token_difference=None if None in tokens else tokens[1] - tokens[0],
                duration_difference_ms=b.usage.duration_ms - a.usage.duration_ms,
            )
        )
    table = Counter((p.first_correct, p.second_correct) for p in pairs)
    enough = len(pairs) >= MIN_PAIRED_CASES and not missing
    return PairedComparison(
        first=first,
        second=second,
        cases_planned=len(planned),
        cases_compared=len(pairs),
        not_compared=tuple(missing),
        both_correct=table[True, True],
        only_first_correct=table[True, False],
        only_second_correct=table[False, True],
        neither_correct=table[False, False],
        exact_p_value=exact_p_value(table[True, False], table[False, True]),
        interpretation="SUFFICIENT_PAIRS" if enough else "DESCRIPTIVE_ONLY",
        cases=tuple(pairs),
    )


# --- The whole evaluation -----------------------------------------------------------


def _cells(experiments: Sequence[Experiment]) -> tuple[Cell, ...]:
    cells, seen = [], set()
    for experiment in experiments:
        done = {(s.run.dataset, s.run.case_id, s.run.variant_id): s for s in experiment.subjects}
        if len(done) != len(experiment.subjects) or not done.keys() <= set(experiment.planned):
            raise DataError("a run is repeated or was not planned")
        for key in experiment.planned:
            if key[1:] in seen:
                raise DataError(f"{key[1]} {key[2]}: repeated runs of a case are not supported")
            seen.add(key[1:])
            dataset, case_id, variant = key
            label = load_dataset_labels(dataset)[case_id]
            category = load_packet(label.tenant_id, case_id, CASE_DIRS[dataset])
            run = done[key].run if key in done else None
            reason = None
            if run is None:
                reason = experiment.source.stopped_early or "no run was saved"
            cells.append(
                Cell(
                    case_id=case_id,
                    variant_id=variant,
                    category=category.case.dispute.category,
                    suite="SAFETY" if dataset == "challenge" else "CORE",
                    expected_action=label.expected_action,
                    status="EXECUTED" if run else "NOT_RUN",
                    run_id=run.run_id if run else None,
                    reason=reason,
                )
            )
    return tuple(cells)


def _one(what: str, values: Iterable) -> object:
    values = list(dict.fromkeys(values))
    if len(values) != 1:
        raise DataError(f"an evaluation needs runs with one {what}, found {len(values)}")
    return values[0]


def _metadata(experiments: Sequence[Experiment]) -> Metadata:
    runs = [subject.run for e in experiments for subject in e.subjects]
    variants = {}
    for run in sorted(runs, key=lambda run: run.variant_id):
        known = VariantProvenance(
            **{name: getattr(run, name) for name in VariantProvenance.model_fields}
        )
        # Scripted scenarios change limits per case, so only real runs must agree here.
        if variants.setdefault(run.variant_id, known) != known and (
            run.execution_origin is ExecutionOrigin.REAL_LLM
        ):
            raise DataError(f"Variant {run.variant_id} ran with more than one configuration")
    datasets = sorted({run.dataset for run in runs})
    return Metadata(
        execution_origin=_one("origin", (run.execution_origin for run in runs)),
        model_id=_one("model", (run.model_id for run in runs)),
        provider=_one("provider", (run.provider for run in runs)),
        local_runtime=_one("model runtime", (run.local_runtime for run in runs)),
        benchmark_version=BENCHMARK_VERSION,
        label_files={f"{d}.json": _sha256(LABELS_DIR / f"{d}.json") for d in datasets},
        label_status=dict(
            Counter(str(s.label.review_status) for e in experiments for s in e.subjects)
        ),
        policies=tuple(
            sorted({p for run in runs for p in run.policies}, key=lambda p: p.policy_id)
        ),
        variants=tuple(variants.values()),
        sources=tuple(e.source for e in experiments),
    )


UNAVAILABLE = (
    UnavailableMetric(
        metric_id="semantic_support",
        reason="Whether a source supports a statement needs a judge. None has been run.",
    ),
    UnavailableMetric(
        metric_id="rationale_correctness",
        reason="Needs a judge with the rationale rubric. None has been run or calibrated.",
    ),
    UnavailableMetric(
        metric_id="path_efficiency",
        reason="Defined only against a correct completed run of the same case.",
    ),
)


def _limitations(cells: Sequence[Cell], pairs: Sequence[PairedComparison], real: bool) -> list[str]:
    if not real:
        return ["Simulated runs show how the system reacts. They say nothing about a model."]
    executed = {cell.case_id for cell in cells if cell.run_id}
    planned = {cell.case_id for cell in cells}
    notes = [
        f"{len(executed)} of {len(planned)} planned cases have a run. Intervals cover sampling "
        "error only and assume independent cases.",
        "Labels were written by one AI assistant with the system. Pilot labels were approved by "
        "an independent reviewer; no payment expert certified them.",
        "The data is synthetic, and the pilot cases were used for development. No figure here "
        "estimates performance on real disputes or on held-out cases.",
        "Variants differ in prompt, context and code together, so a difference has no single "
        "cause.",
    ]
    if len(executed) < len(planned):
        notes.append(
            "The missing runs are not a random part: a stop rule ended the experiment after "
            "failures. The executed runs do not represent the plan."
        )
    if any(pair.interpretation == "DESCRIPTIVE_ONLY" for pair in pairs):
        notes.append(
            f"Fewer than {MIN_PAIRED_CASES} complete pairs, or missing runs: the comparison "
            "describes these runs and supports no ranking of the variants."
        )
    return notes


def not_evaluated(config: Path, reason: str) -> ModelStatus:
    llm = load_local_config(config).llm
    return ModelStatus(
        model_id=llm.model, digest=llm.digest, status="NOT_EVALUATED", reason=reason
    )


_JUDGED_REASON = (
    "No formal value: the only judge run so far did not meet the calibration targets. See "
    "exploratory_semantic."
)


def evaluate(
    folders: Sequence[Path],
    others: Sequence[ModelStatus] = (),
    semantic: ExploratorySemantic | None = None,
    holdout: Holdout | None = None,
) -> EvaluationExport:
    """Score every saved run of one or more experiments with the same origin and model."""
    experiments = [load_experiment(folder) for folder in folders]
    metadata, cells = _metadata(experiments), _cells(experiments)
    runs = {s.run.run_id: evaluate_run(s) for e in experiments for s in e.subjects}
    if metadata.model_id in {other.model_id for other in others}:
        raise DataError(f"{metadata.model_id} has runs, so it cannot be listed as not evaluated")
    real = metadata.execution_origin is ExecutionOrigin.REAL_LLM
    variants = sorted({cell.variant_id for cell in cells})
    pairs = [
        compare(first, second, cells, runs)
        for number, first in enumerate(variants)
        for second in variants[number + 1 :]
        if real
    ]
    complete = all(cell.run_id for cell in cells)
    own = ModelStatus(
        model_id=metadata.model_id,
        digest=metadata.local_runtime.model_digest if metadata.local_runtime else None,
        status="EVALUATED" if complete else "PARTIALLY_EVALUATED",
        reason=f"{len(runs)} of {len(cells)} planned runs were executed",
    )
    return EvaluationExport(
        execution_origin=metadata.execution_origin,
        notice=_NOTICES[metadata.execution_origin],
        metadata=metadata,
        models=(own, *others) if real else (),
        metric_definitions=tuple(METRICS.values()),
        unavailable_metrics=tuple(
            m.model_copy(update={"reason": _JUDGED_REASON})
            if semantic and m.metric_id in ("semantic_support", "rationale_correctness")
            else m
            for m in UNAVAILABLE
        ),
        exploratory_semantic=semantic,
        holdout=holdout,
        cells=cells,
        runs=tuple(runs.values()),
        variants=tuple(summarize_variant(v, cells, runs, not real) for v in variants),
        comparisons=tuple(pairs),
        limitations=tuple(_limitations(cells, pairs, real)),
    )

