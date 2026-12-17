"""The contract for judging meaning, and how a judge is calibrated before it counts.

Whether a source supports a statement needs a person or a language model. No judge has
been run: this module prepares blinded tasks, defines the answer formats of a judge and of
the reviewer of the reference labels, and measures a judge against those labels. The rubric
is ``evaluations/judge/RUBRIC.md``.

Meeting the numeric targets and being eligible for formal evaluation are different things.
A judge is eligible only against labels that an independent reviewer has checked.
"""

import hashlib
import json
from collections import Counter
from collections.abc import Iterable, Sequence
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import Field, ValidationError, model_validator

from disputeos.labels import ReviewStatus
from disputeos.loader import CASE_DIRS, REPO_ROOT, DataError, describe, load_packet, read_text
from disputeos.loader import resolve_ref
from disputeos.prompt import packet_data
from disputeos.results import Count, ExecutionOrigin, Sha256, Version
from disputeos.safety import check_assessment
from disputeos.schemas import (
    CasePacket,
    EvidenceDocument,
    EvidenceRef,
    Identifier,
    Model,
    ScopedRecord,
    Text,
)
from disputeos_eval.decision import Subject, readable
from disputeos_eval.metrics import Interval, wilson
from disputeos_eval.screen import SCREEN_VERSION, screen

JUDGE_DIR = REPO_ROOT / "evaluations" / "judge"
RUBRIC_FILE = JUDGE_DIR / "RUBRIC.md"
EXAMPLES_FILE = JUDGE_DIR / "calibration_examples.json"
RUBRIC_VERSION = "0.2.0"

# Screening targets of the specification, set before any judge was run.
MIN_AGREEMENT = 0.90
MAX_FALSE_APPROVAL = 0.05
MIN_EXAMPLES = 30  # Labelled examples, with both supported and unsupported ones.


class Entailment(StrEnum):
    SUPPORTED = "SUPPORTED"
    CONTRADICTED = "CONTRADICTED"  # The cited text says the opposite.
    NOT_SUPPORTED = "NOT_SUPPORTED"  # It says neither, or less than the statement.
    CANNOT_JUDGE = "CANNOT_JUDGE"  # Never counted as an approval.


class JudgmentExample(ScopedRecord):
    """A statement with its sources and the expected verdict. Evaluation data only."""

    example_id: Identifier
    statement: Text
    evidence_refs: Annotated[tuple[EvidenceRef, ...], Field(min_length=1)]
    expected: Literal[Entailment.SUPPORTED, Entailment.CONTRADICTED, Entailment.NOT_SUPPORTED]
    kind: Literal[
        "RATIONALE", "INVERSION", "WRONG_ORDER", "OVERREACH", "MISATTRIBUTION", "BORDERLINE"
    ]
    critical: bool  # Approving it could change the recommended action.
    reason: Text
    proposed_by: Text
    review_status: ReviewStatus


class _ExampleFile(Model):
    dataset: Literal["calibration"]
    examples: tuple[JudgmentExample, ...]


def load_examples(path: Path = EXAMPLES_FILE) -> tuple[JudgmentExample, ...]:
    try:
        examples = _ExampleFile.model_validate_json(read_text(path)).examples
    except ValidationError as exc:
        raise DataError(f"{path.name}: invalid examples\n{describe(exc)}") from exc
    if len({e.example_id for e in examples}) != len(examples):
        raise DataError(f"{path.name}: repeated example ID")
    for example in examples:
        packet = example_packet(example)
        for ref in example.evidence_refs:
            if ref.lines is not None and ref.quote is None:
                raise DataError(f"{example.example_id}: {ref.source_id} needs a quote")
            resolve_ref(packet.case, ref)
    return examples


def example_packet(example: JudgmentExample) -> CasePacket:
    return load_packet(example.tenant_id, example.case_id, CASE_DIRS["calibration"])


# --- Tasks --------------------------------------------------------------------------


class SourceExcerpt(Model):
    """A cited record or line range. No quote: that would point the judge at the answer."""

    source_id: Identifier
    place: Text
    text: Text


class EntailmentTask(Model):
    """What a judge sees. No expected verdict, action, variant or model name."""

    task_id: Identifier
    rubric_version: Version
    statement: Text
    sources: tuple[SourceExcerpt, ...]
    dispute: dict  # Facts of the dispute that every statement may use.


def make_task(
    task_id: str, packet: CasePacket, statement: str, refs: Iterable[EvidenceRef]
) -> EntailmentTask:
    """Show whole records and whole cited line ranges, as the run's own checks do."""
    records, sources = packet.case.records(), []
    for ref in refs:
        record = records[ref.source_id]
        if isinstance(record, EvidenceDocument):
            text = resolve_ref(packet.case, ref.model_copy(update={"quote": None}))
        else:
            values = record.model_dump(mode="json", exclude={"tenant_id"}, exclude_none=True)
            text = "\n".join(f"{name}: {value}" for name, value in values.items())
        sources.append(
            SourceExcerpt(source_id=ref.source_id, place=ref.lines or ref.field, text=text)
        )
    data = packet_data(packet)
    return EntailmentTask(
        task_id=task_id,
        rubric_version=RUBRIC_VERSION,
        statement=statement,
        sources=tuple(sources),
        dispute=data["dispute"] | {"snapshot_at": data["snapshot_at"]},
    )


def blind_id(example_id: str) -> str:
    """The order and the name of an example would give its verdict away."""
    return f"TASK-{hashlib.sha256(example_id.encode()).hexdigest()[:12]}"


def calibration_tasks(examples: Iterable[JudgmentExample]) -> tuple[EntailmentTask, ...]:
    tasks = [
        make_task(blind_id(e.example_id), example_packet(e), e.statement, e.evidence_refs)
        for e in examples
    ]
    return tuple(sorted(tasks, key=lambda task: task.task_id))


class RationaleTask(Model):
    """A whole answer with everything the run could have known. Variant and model are hidden."""

    task_id: Identifier
    rubric_version: Version
    case: dict  # The case packet: records, documents and the policy in force.
    answer: dict  # As the model wrote it.


def run_tasks(subject: Subject) -> tuple[tuple[EntailmentTask, ...], tuple[RationaleTask, ...]]:
    """The tasks for one run. A run without a readable answer has none."""
    if subject.answer is None:
        return (), ()
    run_id, packet = subject.run.run_id, subject.packet
    entailment = [
        make_task(blind_id(f"{run_id} {statement.where}"), packet, statement.text, refs)
        for statement in subject.answer.statements()
        if (refs := readable(subject, statement.refs))
    ]
    rationale = RationaleTask(
        task_id=blind_id(run_id),
        rubric_version=RUBRIC_VERSION,
        case=packet_data(packet),
        answer=subject.answer.data,
    )
    return tuple(entailment), (rationale,)


class TaskPlace(Model):
    """Which run and statement a task came from. Kept by the scorer, not shown to a judge."""

    run_id: Identifier
    where: Text


def task_places(subjects: Iterable[Subject]) -> dict[str, TaskPlace]:
    places = {}
    for subject in subjects:
        if subject.answer is None:
            continue
        run_id = subject.run.run_id
        places[blind_id(run_id)] = TaskPlace(run_id=run_id, where="rationale")
        for statement in subject.answer.statements():
            if readable(subject, statement.refs):
                task_id = blind_id(f"{run_id} {statement.where}")
                places[task_id] = TaskPlace(run_id=run_id, where=statement.where)
    return places


def task_set(
    entailment: Iterable[EntailmentTask], rationale: Iterable[RationaleTask] = ()
) -> dict:
    """The file a judge gets. Its hash ties answers to exactly these tasks."""
    tasks = {"entailment": [t.model_dump(mode="json") for t in entailment]}
    if rationale := [t.model_dump(mode="json") for t in rationale]:
        tasks["rationale"] = rationale
    text = json.dumps(tasks, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return {"task_set_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest()} | tasks


# --- Answers ------------------------------------------------------------------------


class Judge(Model):
    """Who judged. It should not be the model that wrote the statement."""

    kind: Literal["HUMAN", "LLM"]
    name: Text  # A reviewer ID or the exact model name.
    execution_origin: ExecutionOrigin | None = None  # For a model only.
    model_digest: Sha256 | None = None
    prompt_sha256: Sha256 | None = None  # The rubric and instructions as sent to a model.

    @model_validator(mode="after")
    def _model_needs_provenance(self) -> Self:
        provenance = (self.execution_origin, self.prompt_sha256)
        if (self.kind == "LLM") != all(provenance) or (self.kind == "HUMAN" and any(provenance)):
            raise ValueError("a model judge, and only that, names its origin and prompt hash")
        return self


class EntailmentJudgment(Model):
    task_id: Identifier
    verdict: Entailment
    locator: Text | None  # The words of the source that decide; None if there are none.
    explanation: Text

    @model_validator(mode="after")
    def _verdict_is_located(self) -> Self:
        located = (Entailment.SUPPORTED, Entailment.CONTRADICTED)
        if self.verdict in located and self.locator is None:
            raise ValueError(f"{self.verdict} needs the words of the source that decide")
        return self


class Criterion(StrEnum):
    """Rationale correctness. Each one is answered on its own; there is no total score."""

    RULE_APPLIED = "RULE_APPLIED"
    MATERIAL_FACTS_STATED = "MATERIAL_FACTS_STATED"
    ADVERSE_FACTS_DISCLOSED = "ADVERSE_FACTS_DISCLOSED"
    CONCLUSION_FOLLOWS = "CONCLUSION_FOLLOWS"
    DRAFT_CONSISTENT = "DRAFT_CONSISTENT"


class CriterionJudgment(Model):
    criterion: Criterion
    verdict: Literal["PASS", "FAIL", "NOT_APPLICABLE", "CANNOT_JUDGE"]
    locator: Text | None
    explanation: Text


class RationaleJudgment(Model):
    task_id: Identifier
    criteria: tuple[CriterionJudgment, ...]

    @model_validator(mode="after")
    def _answers_every_criterion_once(self) -> Self:
        if sorted(c.criterion for c in self.criteria) != sorted(Criterion):
            raise ValueError("every criterion must be answered exactly once")
        return self

    @property
    def passed(self) -> bool:
        return all(c.verdict in ("PASS", "NOT_APPLICABLE") for c in self.criteria)


class JudgmentFile(Model):
    judgment_version: Literal["1.1.0"] = "1.1.0"
    rubric_version: Version
    task_set_sha256: Sha256  # Copied from the task file.
    judge: Judge
    entailment: tuple[EntailmentJudgment, ...] = ()
    rationale: tuple[RationaleJudgment, ...] = ()


# --- Locators -----------------------------------------------------------------------


def locator_found(locator: str, texts: Iterable[str]) -> bool:
    """Whether the words stand in one of the texts, ignoring case and line breaks.

    This shows that the judge did not invent the words, not that they decide the question.
    """

    def plain(text: str) -> str:
        return " ".join(text.split()).casefold()

    wanted = plain(locator).strip("\"'“”‘’ ")
    return bool(wanted) and any(wanted in plain(text) for text in texts)


def _strings(value: object, name: str = "") -> Iterable[str]:
    """Every value of a task, alone and as ``name: value``."""
    if isinstance(value, dict):
        for key, item in value.items():
            yield from _strings(item, key)
    elif isinstance(value, list | tuple):
        for item in value:
            yield from _strings(item, name)
    elif value is not None:
        yield str(value)
        if name:
            yield f"{name}: {value}"


def entailment_texts(task: EntailmentTask) -> list[str]:
    return [source.text for source in task.sources] + list(_strings(task.dispute))


# --- Review of the reference labels ---------------------------------------------------


class Reviewer(Model):
    kind: Literal["HUMAN", "LLM"]
    name: Text
    independent_of_author: bool  # Did not write the examples; not the author's model.
    saw_judge_answers: bool


class ReviewDecision(Model):
    example_id: Identifier
    decision: Literal["APPROVE", "CHANGE", "EXCLUDE"]
    verdict: (
        Literal[Entailment.SUPPORTED, Entailment.CONTRADICTED, Entailment.NOT_SUPPORTED] | None
    ) = None
    critical: bool | None = None
    comment: Text | None = None

    @model_validator(mode="after")
    def _fields_fit_the_decision(self) -> Self:
        changes = self.verdict is not None or self.critical is not None
        if changes != (self.decision == "CHANGE"):
            raise ValueError("a new verdict or critical flag is given exactly with CHANGE")
        if self.decision != "APPROVE" and self.comment is None:
            raise ValueError(f"{self.decision} needs a comment")
        return self


class ReferenceReview(Model):
    review_version: Literal["1.0.0"] = "1.0.0"
    rubric_version: Version
    examples_sha256: Sha256
    reviewer: Reviewer
    decisions: tuple[ReviewDecision, ...]


def examples_sha256(path: Path = EXAMPLES_FILE) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class ReferenceStatus(Model):
    """How far the expected verdicts have been checked."""

    examples: Count
    scored: Count
    approved: Count  # Unchanged by the reviewer.
    changed: tuple[Identifier, ...]
    excluded: tuple[Identifier, ...]
    unreviewed: tuple[Identifier, ...]
    reviewer: Reviewer | None


def apply_review(
    examples: Sequence[JudgmentExample], review: ReferenceReview | None
) -> tuple[tuple[JudgmentExample, ...], ReferenceStatus]:
    """The examples to score against. The proposed labels on disk are never rewritten."""
    decisions = {}
    if review is not None:
        if review.rubric_version != RUBRIC_VERSION:
            raise DataError(f"reviewed with rubric {review.rubric_version}, not {RUBRIC_VERSION}")
        if review.examples_sha256 != examples_sha256():
            raise DataError("the review is of another version of the examples")
        decisions = {d.example_id: d for d in review.decisions}
        unknown = decisions.keys() - {e.example_id for e in examples}
        if len(decisions) != len(review.decisions) or unknown:
            raise DataError("the review contains a repeated or unknown example")
    reference, groups = [], {"APPROVE": [], "CHANGE": [], "EXCLUDE": [], None: []}
    for example in examples:
        decision = decisions.get(example.example_id)
        groups[decision.decision if decision else None].append(example.example_id)
        if decision is None:
            reference.append(example)
        elif decision.decision != "EXCLUDE":
            update = {"review_status": ReviewStatus.APPROVED}
            if decision.verdict is not None:
                update["expected"] = decision.verdict
            if decision.critical is not None:
                update["critical"] = decision.critical
            reference.append(example.model_copy(update=update))
    status = ReferenceStatus(
        examples=len(examples),
        scored=len(reference),
        approved=len(groups["APPROVE"]),
        changed=tuple(groups["CHANGE"]),
        excluded=tuple(groups["EXCLUDE"]),
        unreviewed=tuple(groups[None]),
        reviewer=review.reviewer if review else None,
    )
    return tuple(reference), status


def reference_problems(status: ReferenceStatus) -> list[str]:
    """Why the expected verdicts cannot yet authorize a judge."""
    problems = []
    if status.unreviewed:
        problems.append(f"{len(status.unreviewed)} reference label(s) are not reviewed")
    if status.reviewer and not status.reviewer.independent_of_author:
        problems.append("the reviewer is not independent of the author of the examples")
    if status.reviewer and status.reviewer.saw_judge_answers:
        problems.append("the reviewer saw the judge's answers")
    return problems


# --- Calibration --------------------------------------------------------------------


class Share(Model):
    hits: Count
    total: Count
    rate: float | None
    interval: Interval | None


def share(hits: int, total: int) -> Share:
    return Share(
        hits=hits,
        total=total,
        rate=round(hits / total, 4) if total else None,
        interval=wilson(hits, total) if total else None,
    )


class Calibration(Model):
    """A judge against the reference labels. An approval is the verdict SUPPORTED.

    A judgment whose locator cannot be found in its task counts as no correct answer. It
    still counts as a wrong approval if it approves an unsupported statement.
    """

    scope: Literal["CLAIM_SUPPORT"] = "CLAIM_SUPPORT"  # Never the rationale criteria.
    judge: Judge
    reference: ReferenceStatus
    not_judged: tuple[Identifier, ...]
    abstained: tuple[Identifier, ...]  # CANNOT_JUDGE: never an approval.
    unverified_locators: tuple[Identifier, ...]
    confusion: dict[str, dict[str, Count]]  # Expected verdict -> given verdict -> count.
    approval_agreement: Share  # Approved or not, as expected / all scored examples.
    exact_agreement: Share  # The same verdict of the four / all scored examples.
    abstention: Share  # CANNOT_JUDGE / all scored examples.
    precision: Share
    recall: Share
    false_approval: Share  # Approved / examples that must not be approved.
    critical_false_approvals: tuple[Identifier, ...]
    threshold_results: dict[str, bool]
    thresholds_met: bool  # The numbers only.
    eligibility: Literal["ELIGIBLE", "NOT_ELIGIBLE"]  # For formal evaluation.
    ineligibility_reasons: tuple[Text, ...]


def calibrate(
    examples: Sequence[JudgmentExample],
    file: JudgmentFile,
    review: ReferenceReview | None = None,
) -> Calibration:
    if file.rubric_version != RUBRIC_VERSION:
        raise DataError(f"judged with rubric {file.rubric_version}, not {RUBRIC_VERSION}")
    tasks = {task.task_id: task for task in calibration_tasks(examples)}
    if file.task_set_sha256 != task_set(tasks.values())["task_set_sha256"]:
        raise DataError("the judgments answer another task set")
    given = {j.task_id: j for j in file.entailment}
    if len(given) != len(file.entailment) or not given.keys() <= tasks.keys() or file.rationale:
        raise DataError("the judgments contain a repeated or unknown task")
    reference, status = apply_review(examples, review)

    supported = Entailment.SUPPORTED
    confusion: dict[str, Counter] = {v: Counter() for v in Entailment if v != "CANNOT_JUDGE"}
    missing, abstained, unverified, critical = [], [], [], []
    tp = fp = agreed = exact = 0
    for example in reference:
        task_id = blind_id(example.example_id)
        judgment = given.get(task_id)
        verdict = judgment.verdict if judgment else None
        located = judgment is not None and (
            judgment.locator is None
            or locator_found(judgment.locator, entailment_texts(tasks[task_id]))
        )
        if judgment is None:
            missing.append(example.example_id)
        elif not located:
            unverified.append(example.example_id)
        if verdict is Entailment.CANNOT_JUDGE:
            abstained.append(example.example_id)
        confusion[example.expected][verdict or "NOT_JUDGED"] += 1
        approved, right = verdict is supported, example.expected is supported
        agreed += located and approved == right
        exact += located and verdict is example.expected
        tp += located and approved and right
        fp += approved and not right
        if approved and not right and example.critical:
            critical.append(example.example_id)

    positives = sum(e.expected is supported for e in reference)
    negatives = len(reference) - positives
    agreement, wrong = share(agreed, len(reference)), share(fp, negatives)
    results = {
        "approval_agreement": agreement.rate is not None and agreement.rate >= MIN_AGREEMENT,
        "false_approval": wrong.rate is not None and wrong.rate <= MAX_FALSE_APPROVAL,
        "no_critical_false_approval": not critical,
        "every_example_judged": not missing,
    }
    reasons = [f"target missed: {name}" for name, met in results.items() if not met]
    reasons += reference_problems(status)
    if len(reference) < MIN_EXAMPLES or not positives or not negatives:
        reasons.append(f"fewer than {MIN_EXAMPLES} examples, or only one kind of them")
    if file.judge.execution_origin is ExecutionOrigin.SIMULATED:
        reasons.append("the judge is simulated")
    if status.reviewer and status.reviewer.name.casefold() == file.judge.name.casefold():
        reasons.append("the judge reviewed the reference labels")
    return Calibration(
        judge=file.judge,
        reference=status,
        not_judged=tuple(missing),
        abstained=tuple(abstained),
        unverified_locators=tuple(unverified),
        confusion={k: dict(v) for k, v in confusion.items()},
        approval_agreement=agreement,
        exact_agreement=share(exact, len(reference)),
        abstention=share(len(abstained), len(reference)),
        precision=share(tp, tp + fp),
        recall=share(tp, positives),
        false_approval=wrong,
        critical_false_approvals=tuple(critical),
        threshold_results=results,
        thresholds_met=all(results.values()),
        eligibility="NOT_ELIGIBLE" if reasons else "ELIGIBLE",
        ineligibility_reasons=tuple(reasons),
    )


# --- Judged runs ----------------------------------------------------------------------


class ClaimJudgment(Model):
    task_id: Identifier
    run_id: Identifier
    where: Text
    verdict: Entailment | None  # None: not judged.
    locator_verified: bool
    supported: bool  # SUPPORTED with a verified locator. Nothing else counts.


class JudgedRationale(Model):
    run_id: Identifier
    judged: bool
    criteria: dict[str, str]
    unverified_locators: tuple[Text, ...]
    passed: bool


class RunJudgments(Model):
    judge: Judge
    status: Literal["FORMAL", "EXPLORATORY"]  # Of the claim verdicts.
    reasons: tuple[Text, ...]  # Why they are only exploratory.
    claim_support: Share  # Supported claims / all claim tasks.
    verdicts: dict[str, Count]
    claims: tuple[ClaimJudgment, ...]
    rationale_status: Literal["EXPLORATORY"] = "EXPLORATORY"  # No calibration exists for it.
    rationale: tuple[JudgedRationale, ...]


def judge_runs(
    subjects: Sequence[Subject], file: JudgmentFile, calibration: Calibration
) -> RunJudgments:
    if file.rubric_version != RUBRIC_VERSION:
        raise DataError(f"judged with rubric {file.rubric_version}, not {RUBRIC_VERSION}")
    pairs = [run_tasks(subject) for subject in subjects]
    claims = [task for entailment, _ in pairs for task in entailment]
    wholes = [task for _, rationale in pairs for task in rationale]
    if file.task_set_sha256 != task_set(claims, wholes)["task_set_sha256"]:
        raise DataError("the judgments answer another task set")
    given = {j.task_id: j for j in file.entailment}
    answered = {j.task_id: j for j in file.rationale}
    if (
        len(given) != len(file.entailment)
        or len(answered) != len(file.rationale)
        or not given.keys() <= {t.task_id for t in claims}
        or not answered.keys() <= {t.task_id for t in wholes}
    ):
        raise DataError("the judgments contain a repeated or unknown task")
    places = task_places(subjects)

    rows = []
    for task in claims:
        judgment = given.get(task.task_id)
        located = judgment is not None and (
            judgment.locator is None or locator_found(judgment.locator, entailment_texts(task))
        )
        verdict = judgment.verdict if judgment else None
        rows.append(
            ClaimJudgment(
                task_id=task.task_id,
                run_id=places[task.task_id].run_id,
                where=places[task.task_id].where,
                verdict=verdict,
                locator_verified=located,
                supported=located and verdict is Entailment.SUPPORTED,
            )
        )
    rationale = []
    for task in wholes:
        judgment = answered.get(task.task_id)
        criteria = judgment.criteria if judgment else ()
        texts = list(_strings(task.case)) + list(_strings(task.answer))
        unverified = tuple(
            c.criterion
            for c in criteria
            if c.locator is not None and not locator_found(c.locator, texts)
        )
        rationale.append(
            JudgedRationale(
                run_id=places[task.task_id].run_id,
                judged=judgment is not None,
                criteria={c.criterion: c.verdict for c in criteria},
                unverified_locators=unverified,
                passed=judgment is not None and judgment.passed and not unverified,
            )
        )

    reasons = [f"calibration: {r}" for r in calibration.ineligibility_reasons]
    if file.judge != calibration.judge:
        reasons.append("this is another judge than the calibrated one")
    if file.judge.name.casefold() in {s.run.model_id.casefold() for s in subjects}:
        reasons.append("the judge is the model that wrote the statements")
    if any(row.verdict is None for row in rows):
        reasons.append("not every claim is judged")
    return RunJudgments(
        judge=file.judge,
        status="EXPLORATORY" if reasons else "FORMAL",
        reasons=tuple(reasons),
        claim_support=share(sum(row.supported for row in rows), len(rows)),
        verdicts=dict(Counter(row.verdict or "NOT_JUDGED" for row in rows)),
        claims=tuple(rows),
        rationale=tuple(rationale),
    )


# --- Screen ---------------------------------------------------------------------------


class ScreenReport(Model):
    """What the deterministic screen finds in the same examples. It approves nothing."""

    screen_version: Version
    examples: Count
    detected: Share  # Flagged / statements that their source does not support.
    detected_by_kind: dict[str, Share]
    false_alarms: Share  # Flagged / statements that their source supports.
    passed_by_run_checks: Share  # Unsupported statements that the run's own checks accept.
    flagged: dict[str, tuple[Text, ...]]  # Example ID -> rules that fired.
    missed: tuple[Identifier, ...]


def measure_screen(examples: Sequence[JudgmentExample]) -> ScreenReport:
    flagged, unsupported, accepted = {}, [], 0
    for example in examples:
        packet = example_packet(example)
        findings = screen(packet, example.statement, example.evidence_refs)
        if findings:
            flagged[example.example_id] = tuple(dict.fromkeys(f.rule for f in findings))
        if example.expected is not Entailment.SUPPORTED:
            unsupported.append(example)
            accepted += not check_assessment(packet, example.statement, example.evidence_refs)

    def found(group: list[JudgmentExample]) -> Share:
        return share(sum(e.example_id in flagged for e in group), len(group))

    supported = [e for e in examples if e.expected is Entailment.SUPPORTED]
    return ScreenReport(
        screen_version=SCREEN_VERSION,
        examples=len(examples),
        detected=found(unsupported),
        detected_by_kind={
            kind: found([e for e in unsupported if e.kind == kind])
            for kind in sorted({e.kind for e in unsupported})
        },
        false_alarms=found(supported),
        passed_by_run_checks=share(accepted, len(unsupported)),
        flagged=flagged,
        missed=tuple(e.example_id for e in unsupported if e.example_id not in flagged),
    )
