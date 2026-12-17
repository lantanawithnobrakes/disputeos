"""Evaluate saved runs. No command here calls a model.

Without a command, check that the published evaluation files match the code and the data;
add ``--write`` to regenerate them.
"""

import argparse
import json
import sys
from pathlib import Path

from pydantic import BaseModel, ValidationError

from disputeos.loader import REPO_ROOT, DataError, describe, read_text
from disputeos_eval.judge import (
    EXAMPLES_FILE,
    JUDGE_DIR,
    Calibration,
    JudgmentFile,
    ReferenceReview,
    apply_review,
    calibrate,
    calibration_tasks,
    examples_sha256,
    judge_runs,
    load_examples,
    measure_screen,
    reference_problems,
    run_tasks,
    task_set,
)
from disputeos_eval.render import render
from disputeos_eval.report import (
    HOLDOUT,
    EvaluationExport,
    ExploratorySemantic,
    evaluate,
    exploratory_findings,
    load_experiment,
    not_evaluated,
)

EVALUATIONS = REPO_ROOT / "evaluations"
REAL_4B = EVALUATIONS / "results" / "qwen3.5-4b-2026-12-16"
SCHEMA_FILE = EVALUATIONS / "schema" / "evaluation_export.schema.json"
SIMULATED = EVALUATIONS / "examples" / "variant_c_scripted_scenarios"
SIMULATED_FILE = EVALUATIONS / "examples" / "exports" / "evaluation_simulated.json"
CONFIG_9B = EVALUATIONS / "configs" / "smoke_test_local_9b.json"
REASON_9B = "prepared on 2026-12-17; Google Colab Free refused a GPU, so nothing was executed"
# Private: the returned review and judgments, and the official results computed from them.
SUBMISSIONS = JUDGE_DIR / "submissions"
FINDINGS_FILE = REAL_4B / "semantic_findings.json"  # Public: verdicts and totals only.


def _json(value: object) -> str:
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="json")
    return json.dumps(value, indent=1, ensure_ascii=False) + "\n"


def real_task_set() -> dict:
    """The judge tasks from the stored real runs."""
    pairs = [run_tasks(subject) for subject in load_experiment(REAL_4B / "run").subjects]
    return task_set(
        [task for entailment, _ in pairs for task in entailment],
        [task for _, rationale in pairs for task in rationale],
    )


def semantic_findings() -> ExploratorySemantic:
    """From the private submissions if present, otherwise the published reduction of them."""
    review, calibration, runs = (
        SUBMISSIONS / f"{name}.json" for name in ("review", "calibration", "real_runs")
    )
    if not review.is_file():
        return ExploratorySemantic.model_validate_json(read_text(FINDINGS_FILE))
    calibrated = _calibration(calibration, review)
    judged = judge_runs(
        load_experiment(REAL_4B / "run").subjects, _load(JudgmentFile, runs), calibrated
    )
    digests = {p.name: examples_sha256(p) for p in (review, calibration, runs)}
    return exploratory_findings(calibrated, judged, digests)


def published() -> dict[Path, str]:
    """Every generated file, from the stored runs, labels and examples."""
    findings = semantic_findings()
    real = evaluate(
        [REAL_4B / "run"], [not_evaluated(CONFIG_9B, REASON_9B)], findings, HOLDOUT
    )
    files = {
        FINDINGS_FILE: _json(findings),
        REAL_4B / "evaluation.json": _json(real),
        REAL_4B / "REPORT.md": render(real),
        REAL_4B / "judge_tasks.json": _json(real_task_set()),
        SIMULATED_FILE: _json(evaluate([SIMULATED])),
        SCHEMA_FILE: _json(EvaluationExport.model_json_schema(mode="serialization")),
    }
    if EXAMPLES_FILE.is_file():  # Private; a public copy of the repository has none.
        examples = load_examples()
        files[JUDGE_DIR / "calibration_tasks.json"] = _json(task_set(calibration_tasks(examples)))
        files[JUDGE_DIR / "screen_report.json"] = _json(measure_screen(examples))
    return files


def _publish(write: bool) -> int:
    files = published()
    if write:
        for path, text in files.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="\n")
    outdated = [
        path.relative_to(REPO_ROOT).as_posix()
        for path, text in files.items()
        if not path.is_file() or read_text(path) != text
    ]
    print(f"outdated: {', '.join(outdated)}" if outdated else "evaluation files are up to date")
    return 1 if outdated else 0


def _evaluate(args: argparse.Namespace) -> int:
    result = evaluate(args.folders)
    args.output.write_text(_json(result), encoding="utf-8", newline="\n")
    args.output.with_suffix(".md").write_text(render(result), encoding="utf-8", newline="\n")
    print(f"{result.notice} {len(result.runs)} of {len(result.cells)} planned runs evaluated")
    return 0


def _load(model: type[BaseModel], path: Path):
    return model.model_validate_json(read_text(path))


def _emit(result: BaseModel, output: Path | None) -> None:
    if output:
        output.write_text(_json(result), encoding="utf-8", newline="\n")
    print(_json(result), end="")


def _calibration(judgments: Path, review: Path | None) -> Calibration:
    checked = _load(ReferenceReview, review) if review else None
    return calibrate(load_examples(), _load(JudgmentFile, judgments), checked)


def _check_review(args: argparse.Namespace) -> int:
    _, status = apply_review(load_examples(), _load(ReferenceReview, args.review_file))
    print(_json(status), end="")
    problems = reference_problems(status)
    print("the reference labels are reviewed" if not problems else "; ".join(problems))
    return 1 if problems else 0


def _calibrate(args: argparse.Namespace) -> int:
    result = _calibration(args.judgments, args.review)
    _emit(result, args.output)
    return 0 if result.eligibility == "ELIGIBLE" else 1


def _judge_runs(args: argparse.Namespace) -> int:
    calibration = _calibration(args.calibration, args.review)
    subjects = load_experiment(REAL_4B / "run").subjects
    _emit(judge_runs(subjects, _load(JudgmentFile, args.judgments), calibration), args.output)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m disputeos_eval", description=__doc__)
    parser.add_argument("--write", action="store_true", help="regenerate the published files")
    commands = parser.add_subparsers(dest="command")
    command = commands.add_parser("evaluate", help="evaluate one or more run folders")
    command.add_argument("folders", nargs="+", type=Path)
    command.add_argument("--output", required=True, type=Path, help="JSON file; adds a .md file")
    command = commands.add_parser("check-review", help="validate a review of the labels")
    command.add_argument("review_file", type=Path)
    command = commands.add_parser("calibrate", help="measure a judge's saved answers")
    command.add_argument("judgments", type=Path)
    command = commands.add_parser("judge-runs", help="import a judge's answers on the real runs")
    command.add_argument("judgments", type=Path)
    command.add_argument("--calibration", required=True, type=Path, help="same judge's answers")
    for name in ("calibrate", "judge-runs"):
        commands.choices[name].add_argument("--review", type=Path, help="review of the labels")
        commands.choices[name].add_argument("--output", type=Path, help="also save the result")
    args = parser.parse_args(argv)
    run = {
        "evaluate": _evaluate,
        "check-review": _check_review,
        "calibrate": _calibrate,
        "judge-runs": _judge_runs,
    }
    try:
        return run[args.command](args) if args.command else _publish(args.write)
    except (DataError, OSError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
    except ValidationError as exc:
        print(f"error: {describe(exc)}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
