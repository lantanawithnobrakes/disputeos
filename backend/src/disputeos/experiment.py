"""Offline experiment runner: run one variant over one dataset and save every run.

It writes ``manifest.json`` (what was run), ``runs.jsonl`` (one record per run),
``summary.json`` (operational counts) and ``traces.jsonl`` (one span per step). It never
reads expected labels and computes no quality metric. ``real.py`` uses the same code for
authorized runs with a model.
"""

import hashlib
import json
import platform
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Literal

import pydantic
from pydantic import Field, ValidationError

from disputeos import __version__
from disputeos.budget import Budget
from disputeos.llm import FakeLLM, LLMClient
from disputeos.loader import (
    CASE_DIRS,
    REPO_ROOT,
    DataError,
    describe,
    load_dataset,
    load_packet,
    read_text,
)
from disputeos.results import ExecutionOrigin, PresentationMode, RunRecord, RunView
from disputeos.runs import config_sha256
from disputeos.schemas import CasePacket, Identifier, Model
from disputeos.trace import Span, ToolCallSpan
from disputeos.variant_a import VariantConfig, trace_variant_a
from disputeos.variant_b import AgentConfig, AgentLimits, run_variant_b
from disputeos.variant_c import HybridConfig, run_variant_c

ARTIFACTS_DIR = REPO_ROOT / "artifacts" / "runs"
DEFAULT_CONFIG = REPO_ROOT / "evaluations" / "configs" / "variant_a_offline.json"
SIMULATED_NOTE = (
    "SIMULATED: a test adapter produced these runs. They are not LLM results and say "
    "nothing about accuracy, cost or speed."
)


class ExperimentConfig(Model):
    """Calibration data is reserved for evaluator calibration, so it cannot be run here.

    ``fake`` is the only provider here. Runs with a model have their own config in
    ``real.py`` and need an explicit authorization.
    """

    name: Identifier
    dataset: Literal["pilot", "development", "challenge"]
    provider: Literal["fake"]
    max_experiment_tokens: Annotated[int, Field(gt=0)]
    max_experiment_calls: Annotated[int, Field(gt=0)]
    variant: Annotated[
        VariantConfig | AgentConfig | HybridConfig, Field(discriminator="variant_id")
    ]


def load_config(path: Path = DEFAULT_CONFIG) -> ExperimentConfig:
    try:
        return ExperimentConfig.model_validate_json(read_text(path))
    except ValidationError as exc:
        raise DataError(f"{path.name}: invalid experiment config\n{describe(exc)}") from exc


def _dataset_sha256(cases_dir: Path) -> str:
    """One hash over the names and contents of all case files."""
    digest = hashlib.sha256()
    for path in sorted(p for p in cases_dir.rglob("*") if p.is_file() and p.name != ".DS_Store"):
        digest.update(path.relative_to(cases_dir).as_posix().encode("utf-8") + b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def summarize(runs: Iterable[RunRecord]) -> dict:
    """Operational counts only. Recommendations are not scored or tallied here."""
    runs = list(runs)
    attempts = [attempt for run in runs for attempt in run.attempts]
    usage = [a.usage for a in attempts if a.usage is not None]
    return {
        "runs": len(runs),
        "execution_origin": dict(Counter(r.execution_origin for r in runs)),
        "decision_source": dict(Counter(r.decision_source for r in runs)),
        "decision_origin": dict(Counter(r.decision_origin for r in runs)),
        "runs_without_model_call": sum(not r.attempts for r in runs),
        "validation_status": dict(Counter(r.result.validation_status for r in runs)),
        "model_calls": len(attempts),
        "attempt_outcome": dict(Counter(a.outcome for a in attempts)),
        "calls_with_reported_usage": len(usage),
        "input_tokens": sum(u.input_tokens for u in usage) if usage else None,
        "output_tokens": sum(u.output_tokens for u in usage) if usage else None,
        "cache_read_tokens": sum(u.cache_read_tokens for u in usage) if usage else None,
        "reasoning_tokens": sum(u.reasoning_tokens or 0 for u in usage) if usage else None,
    }


def performance_report(runs: Iterable[RunRecord]) -> dict:
    """The only entry point for LLM performance figures. Simulated runs never count."""
    runs = list(runs)
    eligible = [r for r in runs if r.execution_origin is ExecutionOrigin.REAL_LLM]
    return {
        "eligible_runs": len(eligible),
        "excluded_simulated_runs": len(runs) - len(eligible),
        "metrics": None,
        "note": (
            "Scoring is not implemented."
            if eligible
            else "No real LLM run exists, so no performance figure can be reported."
        ),
    }


def summarize_traces(spans: Iterable[Span]) -> dict:
    spans = list(spans)
    calls = [span for span in spans if isinstance(span, ToolCallSpan)]
    return {
        "termination": dict(Counter(s.termination for s in spans if s.kind == "RUN")),
        "tool_calls_requested": len(calls),
        "tool_calls_executed": sum(call.executed for call in calls),
        "tool_errors": dict(Counter(call.error for call in calls if call.error)),
    }


def run_case(
    packet: CasePacket,
    client: LLMClient,
    variant: VariantConfig | AgentLimits,
    **options: object,
) -> tuple[RunRecord, tuple[Span, ...]]:
    """Run one variant."""
    if isinstance(variant, HybridConfig):
        return run_variant_c(packet, client, variant, **options)
    if isinstance(variant, AgentConfig):
        return run_variant_b(packet, client, variant, **options)
    return trace_variant_a(packet, client, variant, **options)


def execute(
    jobs: Sequence[tuple[CasePacket, VariantConfig | AgentLimits]],
    client: LLMClient,
    budget: Budget,
    *,
    config: Model,
    dataset: str,
    note: str,
    out_dir: Path | None = None,
    environment: dict | None = None,
    stop_after: Callable[[RunRecord], str | None] = lambda run: None,
) -> Path:
    """Run the jobs in order and save every run at once, so that a crash loses nothing.

    ``stop_after`` may end the experiment with a reason. An exhausted budget always does.
    """
    started_at = datetime.now(UTC).replace(microsecond=0)
    experiment_id = f"EXP-{config.name}-{started_at:%Y%m%dT%H%M%SZ}"
    out_dir = out_dir or ARTIFACTS_DIR / experiment_id
    try:
        out_dir.mkdir(parents=True)
    except FileExistsError:
        raise DataError(f"{out_dir.name}: output directory already exists") from None

    runs: list[RunRecord] = []
    spans: list[Span] = []
    manifest = {
        "experiment_id": experiment_id,
        "note": note,
        "execution_origin": client.origin,
        "model_id": client.model_id,
        "started_at": f"{started_at:%Y-%m-%dT%H:%M:%SZ}",
        "config": config.model_dump(mode="json"),
        "config_sha256": config_sha256(config),
        "dataset_sha256": _dataset_sha256(CASE_DIRS[dataset]),
        "cases_planned": len({packet.case.dispute.case_id for packet, _ in jobs}),
        "cases_run": 0,
        "runs_planned": len(jobs),
        "runs_saved": 0,
        "stopped_early": "interrupted",  # Replaced when the experiment ends by itself.
        "environment": {
            "disputeos": __version__,
            "python": platform.python_version(),
            "pydantic": pydantic.VERSION,
            **(environment or {}),
        },
    }

    def save() -> None:
        manifest["cases_run"] = len({run.case_id for run in runs})
        manifest["runs_saved"] = len(runs)
        summary = {
            "note": note,
            "operational": summarize(runs),
            "budget": budget.report(),
            "llm_performance": performance_report(runs),
            "agent": summarize_traces(spans),
        }
        for name, content in (("manifest.json", manifest), ("summary.json", summary)):
            text = json.dumps(content, indent=2) + "\n"
            (out_dir / name).write_text(text, encoding="utf-8", newline="\n")

    save()
    text_mode = {"mode": "w", "encoding": "utf-8", "newline": "\n"}
    try:
        with (
            (out_dir / "runs.jsonl").open(**text_mode) as run_file,
            (out_dir / "traces.jsonl").open(**text_mode) as trace_file,
        ):
            stopped = None
            for packet, variant in jobs:
                run, trace = run_case(
                    packet,
                    client,
                    variant,
                    experiment_id=experiment_id,
                    dataset=dataset,
                    budget=budget,
                )
                runs.append(run)
                spans += trace
                run_file.write(run.model_dump_json() + "\n")
                trace_file.write("".join(span.model_dump_json() + "\n" for span in trace))
                run_file.flush(), trace_file.flush()
                if budget.refused or budget.overrun:  # This run is on record as not analysed.
                    stopped = "the budget cannot cover another model call"
                    if budget.overrun:
                        stopped = "a call cost more than its worst-case estimate"
                else:
                    stopped = stop_after(run)
                if stopped is not None:
                    break
        manifest["stopped_early"] = stopped
    finally:
        save()
    return out_dir


def run_experiment(
    config: ExperimentConfig,
    out_dir: Path | None = None,
    client: LLMClient | None = None,
) -> Path:
    """Run every case of the configured dataset offline and return the output directory."""
    client = client or FakeLLM()
    if client.origin is not ExecutionOrigin.SIMULATED:
        raise DataError("real LLM runs are not authorized here")
    cases_dir = CASE_DIRS[config.dataset]
    jobs = [
        (load_packet(bundle.dispute.tenant_id, case_id, cases_dir), config.variant)
        for case_id, bundle in load_dataset(cases_dir).items()
    ]
    return execute(
        jobs,
        client,
        Budget(config.max_experiment_tokens, config.max_experiment_calls),
        config=config,
        dataset=config.dataset,
        note=SIMULATED_NOTE,
        out_dir=out_dir,
    )


def load_runs(path: Path) -> tuple[RunRecord, ...]:
    runs = []
    for number, line in enumerate(read_text(path).splitlines(), start=1):
        try:
            runs.append(RunRecord.model_validate_json(line))
        except ValidationError as exc:
            raise DataError(f"{path.name} line {number}: invalid run\n{describe(exc)}") from exc
    return tuple(runs)


def replay(path: Path, case_id: str, variant_id: str | None = None) -> RunView:
    """Show a saved run. Its origin stays what it was when it ran."""
    for run in load_runs(path):
        if run.case_id == case_id and variant_id in (None, run.variant_id):
            return RunView(presentation_mode=PresentationMode.REPLAY, run=run)
    raise DataError(f"{path.name}: no run for case {case_id!r}")
