"""One JSON file with cases, saved runs and traces for a static replay page.

The page needs no server, no key and no database. The file names its origin once and
holds runs of that origin only, so simulated and real runs cannot share one notice.
Human reviews stay out: they may name people.
"""

from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from disputeos.experiment import SIMULATED_NOTE, load_runs
from disputeos.loader import CASE_DIRS, DataError, load_packet
from disputeos.real import REAL_NOTE
from disputeos.results import ExecutionOrigin, PresentationMode, RunRecord
from disputeos.schemas import CasePacket, Model, Text
from disputeos.trace import Span, load_traces

_NOTICES = {ExecutionOrigin.SIMULATED: SIMULATED_NOTE, ExecutionOrigin.REAL_LLM: REAL_NOTE}


class ReplayRun(Model):
    run: RunRecord
    trace: tuple[Span, ...]


class ReplayBundle(Model):
    bundle_version: Literal["0.1.0"] = "0.1.0"
    presentation_mode: Literal[PresentationMode.REPLAY] = PresentationMode.REPLAY
    execution_origin: ExecutionOrigin
    notice: Text  # To be shown wherever a run of this file is shown.
    cases: tuple[CasePacket, ...]
    runs: Annotated[tuple[ReplayRun, ...], Field(min_length=1)]

    @model_validator(mode="after")
    def _has_one_origin(self) -> Self:
        if {item.run.execution_origin for item in self.runs} != {self.execution_origin}:
            raise ValueError("all runs of a bundle must have its execution_origin")
        if self.notice != _NOTICES[self.execution_origin]:
            raise ValueError("the notice does not fit the execution_origin")
        return self


def build_bundle(run_dir: Path) -> ReplayBundle:
    runs = load_runs(run_dir / "runs.jsonl")
    traces = load_traces(run_dir / "traces.jsonl")
    origins = {run.execution_origin for run in runs}
    if len(origins) != 1:
        raise DataError("a replay file needs runs of exactly one origin")
    origin = origins.pop()
    keys = dict.fromkeys((run.tenant_id, run.case_id, run.dataset) for run in runs)
    return ReplayBundle(
        execution_origin=origin,
        notice=_NOTICES[origin],
        cases=tuple(load_packet(t, case_id, CASE_DIRS[dataset]) for t, case_id, dataset in keys),
        runs=tuple(ReplayRun(run=run, trace=traces.get(run.run_id, ())) for run in runs),
    )
