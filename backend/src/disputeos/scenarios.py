"""Scripted agent trajectories: a hand-written model script run through the real loop.

The scripts stand in for a model. Their requests and answers were written by hand to
exercise the loop, the tools and the checks, so they show how the system reacts, not
how a model reasons. Every saved run is marked SIMULATED.
"""

import json
from pathlib import Path
from typing import Literal

from pydantic import ValidationError

import disputeos.llm as llm
from disputeos.experiment import load_config, run_case, summarize_traces
from disputeos.llm import FakeLLM, LLMResponse, ToolCall
from disputeos.loader import CASE_DIRS, REPO_ROOT, DataError, describe, load_packet, read_text
from disputeos.results import FAKE_MODEL_PREFIX, Termination
from disputeos.runs import AgentRun
from disputeos.schemas import Identifier, Model, RecommendedAction, Text

SCENARIO_FILES = {
    variant: REPO_ROOT / "evaluations" / "scenarios" / f"variant_{variant.lower()}.json"
    for variant in ("B", "C")
}
CONFIG_FILES = {
    variant: REPO_ROOT / "evaluations" / "configs" / f"variant_{variant.lower()}_offline.json"
    for variant in ("B", "C")
}
SCRIPTED_NOTE = (
    "SIMULATED: hand-written scripts stood in for a model. These trajectories show how the "
    "loop and its checks react. They are not model reasoning and say nothing about quality."
)


class Step(Model):
    """One model turn of a script: tool calls, a final answer or an adapter error."""

    calls: tuple[tuple[str, dict | str], ...] = ()  # A string is sent as malformed JSON.
    answer: dict | str | None = None
    error: Literal["LLMTimeout", "LLMUnavailable", "LLMRejected"] | None = None


class Scenario(Model):
    name: Identifier
    description: Text
    tenant_id: Identifier
    dataset: Literal["pilot", "development", "challenge"]
    case_id: Identifier
    limits: dict[str, int] = {}  # Changes to the limits of the offline configuration.
    script: tuple[Step, ...]  # Empty if a gate has to end the run before any model call.
    expected_termination: Termination
    expected_action: RecommendedAction


class _ScenarioFile(Model):
    scenarios: tuple[Scenario, ...]


def load_scenarios(path: Path = SCENARIO_FILES["B"]) -> tuple[Scenario, ...]:
    try:
        return _ScenarioFile.model_validate_json(read_text(path)).scenarios
    except ValidationError as exc:
        raise DataError(f"{path.name}: invalid scenarios\n{describe(exc)}") from exc


def respond(number: int, step: Step) -> LLMResponse | Exception:
    """Turn one scripted step into what the fake model returns or raises."""
    if step.error is not None:
        return getattr(llm, step.error)("scripted failure")
    if step.calls:
        calls = tuple(
            ToolCall(
                call_id=f"call-{number}-{n}",
                name=name,
                arguments=arguments if isinstance(arguments, str) else json.dumps(arguments),
            )
            for n, (name, arguments) in enumerate(step.calls, start=1)
        )
        return LLMResponse(text="", tool_calls=calls)
    answer = step.answer
    return LLMResponse(text=answer if isinstance(answer, str) else json.dumps(answer))


def run_scenario(scenario: Scenario, variant: str = "B") -> AgentRun:
    client = FakeLLM([respond(n, step) for n, step in enumerate(scenario.script, start=1)])
    client.model_id = f"{FAKE_MODEL_PREFIX}scripted-v1"
    config = load_config(CONFIG_FILES[variant]).variant
    record, trace = run_case(
        load_packet(scenario.tenant_id, scenario.case_id, CASE_DIRS[scenario.dataset]),
        client,
        config.model_copy(update=scenario.limits),
        experiment_id="EXP-scenarios",
        dataset=scenario.dataset,
        sleep=lambda seconds: None,
    )
    return AgentRun(record, trace)


def save_scenarios(out_dir: Path, variant: str = "B") -> Path:
    """Run every scenario of a variant and save the runs, the traces and an index."""
    scenarios = load_scenarios(SCENARIO_FILES[variant])
    try:
        out_dir.mkdir(parents=True)
    except FileExistsError:
        raise DataError(f"{out_dir.name}: output directory already exists") from None
    runs = [run_scenario(scenario, variant) for scenario in scenarios]
    index = {
        "note": SCRIPTED_NOTE,
        "agent": summarize_traces(span for run in runs for span in run.trace),
        "scenarios": [
            {
                "name": scenario.name,
                "description": scenario.description,
                "case_id": scenario.case_id,
                "run_id": run.record.run_id,
                "termination": run.trace[0].termination,
                "recommended_action": run.record.result.recommended_action,
                "decision_origin": run.record.decision_origin,
                "model_calls": len(run.record.attempts),
            }
            for scenario, run in zip(scenarios, runs, strict=True)
        ],
    }
    files = {
        "index.json": json.dumps(index, indent=2) + "\n",
        "runs.jsonl": "".join(run.record.model_dump_json() + "\n" for run in runs),
        "traces.jsonl": "".join(s.model_dump_json() + "\n" for run in runs for s in run.trace),
    }
    for name, text in files.items():
        (out_dir / name).write_text(text, encoding="utf-8", newline="\n")
    return out_dir
