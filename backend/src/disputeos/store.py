"""Local SQLite storage of analysis runs and human review decisions.

Runs and reviews are only ever added. Triggers in the database refuse changes and
deletions, and every run is compared with its hash when it is read. A review is an
internal note about a run: it changes no run, sends nothing and moves no money.

``CaseView`` is the read model for a future browser interface. It is plain JSON.
"""

import hashlib
import json
import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path

from pydantic import ValidationError

from disputeos.experiment import load_runs
from disputeos.loader import CASE_DIRS, REPO_ROOT, DataError, describe, load_packet
from disputeos.results import RunRecord, Sha256
from disputeos.schemas import CasePacket, Identifier, Model, Text, UtcTimestamp
from disputeos.trace import Span, check_trace, load_traces, parse_span

DEFAULT_DB = REPO_ROOT / "artifacts" / "disputeos.db"
_SCHEMA_VERSION = 1
_SCHEMA = """
CREATE TABLE runs (
    run_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    case_id TEXT NOT NULL,
    record TEXT NOT NULL,
    trace TEXT NOT NULL,
    sha256 TEXT NOT NULL
);
CREATE INDEX runs_by_case ON runs (tenant_id, case_id);
CREATE TABLE reviews (
    review_id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL REFERENCES runs (run_id),
    run_sha256 TEXT NOT NULL,
    decision TEXT NOT NULL CHECK (decision IN ('CONFIRMED', 'REJECTED', 'ESCALATED')),
    reason TEXT NOT NULL CHECK (length(trim(reason)) > 0),
    reviewer TEXT NOT NULL,
    reviewed_at TEXT NOT NULL
);
"""
_APPEND_ONLY = """
CREATE TRIGGER {table}_no_{event} BEFORE {event} ON {table}
BEGIN SELECT RAISE(ABORT, '{table} are append-only'); END;
"""


class ReviewDecision(StrEnum):
    CONFIRMED = "CONFIRMED"  # The reviewer agrees with the recommendation.
    REJECTED = "REJECTED"
    ESCALATED = "ESCALATED"  # Somebody else has to decide.


class Review(Model):
    """What a person decided about one run. ``reviewer`` is a name they give; no login."""

    review_id: int
    run_id: Identifier
    run_sha256: Sha256  # The run exactly as the reviewer saw it.
    decision: ReviewDecision
    reason: Text
    reviewer: Identifier
    reviewed_at: UtcTimestamp


class ReviewedRun(Model):
    run: RunRecord
    run_sha256: Sha256
    trace: tuple[Span, ...]
    reviews: tuple[Review, ...]  # Oldest first. The last one is the current decision.


class CaseView(Model):
    """One case with everything that was run and decided about it."""

    packet: CasePacket
    runs: tuple[ReviewedRun, ...]  # Oldest first.


def _sha256(record: str, trace: str) -> str:
    return hashlib.sha256(f"{record}\n{trace}".encode()).hexdigest()


class Store:
    """One SQLite file. Every read and review names the tenant it is meant for."""

    def __init__(self, path: Path = DEFAULT_DB) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._open() as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version == 0:
                triggers = "".join(
                    _APPEND_ONLY.format(table=table, event=event)
                    for table in ("runs", "reviews")
                    for event in ("UPDATE", "DELETE")
                )
                db.executescript(
                    f"BEGIN;{_SCHEMA}{triggers}PRAGMA user_version = {_SCHEMA_VERSION};COMMIT;"
                )
            elif version != _SCHEMA_VERSION:
                raise DataError(f"{path.name}: unknown database version {version}")

    @contextmanager
    def _open(self) -> Iterator[sqlite3.Connection]:
        """A connection that commits on success and is always closed."""
        try:
            with closing(sqlite3.connect(self.path)) as db, db:
                db.row_factory = sqlite3.Row
                db.execute("PRAGMA foreign_keys = ON")
                yield db
        except sqlite3.DatabaseError as exc:
            raise DataError(f"{self.path.name}: {exc}") from exc

    def save_run(self, run: RunRecord, trace: tuple[Span, ...] = ()) -> bool:
        """Add one run. False if exactly this run is already stored."""
        if trace:
            check_trace(trace)
            if trace[0].run_id != run.run_id:
                raise DataError("the trace belongs to another run")
        record = run.model_dump_json()
        spans = json.dumps([span.model_dump(mode="json") for span in trace])
        with self._open() as db:
            known = db.execute("SELECT * FROM runs WHERE run_id = ?", (run.run_id,)).fetchone()
            if known is not None:
                if (known["record"], known["trace"]) != (record, spans):
                    raise DataError(f"run {run.run_id} is already stored with other content")
                return False
            db.execute(
                "INSERT INTO runs VALUES (?, ?, ?, ?, ?, ?)",
                (run.run_id, run.tenant_id, run.case_id, record, spans, _sha256(record, spans)),
            )
        return True

    def import_directory(self, run_dir: Path) -> int:
        """Add the runs of a saved experiment. Returns how many were new."""
        traces = load_traces(run_dir / "traces.jsonl")
        runs = load_runs(run_dir / "runs.jsonl")
        return sum(self.save_run(run, traces.get(run.run_id, ())) for run in runs)

    def _load(self, rows: Iterable[sqlite3.Row], db: sqlite3.Connection) -> list[ReviewedRun]:
        loaded = []
        for row in rows:
            if _sha256(row["record"], row["trace"]) != row["sha256"]:
                raise DataError(f"run {row['run_id']} was changed after it was saved")
            reviews = db.execute(
                "SELECT * FROM reviews WHERE run_id = ? ORDER BY review_id", (row["run_id"],)
            )
            try:
                loaded.append(
                    ReviewedRun(
                        run=RunRecord.model_validate_json(row["record"]),
                        run_sha256=row["sha256"],
                        trace=tuple(parse_span(json.dumps(s)) for s in json.loads(row["trace"])),
                        reviews=tuple(
                            Review.model_validate_json(json.dumps(dict(review)))
                            for review in reviews
                        ),
                    )
                )
            except ValidationError as exc:
                raise DataError(f"run {row['run_id']}: invalid data\n{describe(exc)}") from exc
        return loaded

    def run(self, tenant_id: str, run_id: str) -> ReviewedRun:
        with self._open() as db:
            query = "SELECT * FROM runs WHERE run_id = ? AND tenant_id = ?"
            found = self._load(db.execute(query, (run_id, tenant_id)), db)
        if not found:  # The same answer whether the run is unknown or another tenant's.
            raise DataError(f"no run {run_id!r} for this tenant")
        return found[0]

    def case(self, tenant_id: str, case_id: str) -> CaseView:
        """The case as it is in its dataset, with its history from this database."""
        with self._open() as db:
            query = "SELECT * FROM runs WHERE tenant_id = ? AND case_id = ? ORDER BY rowid"
            runs = self._load(db.execute(query, (tenant_id, case_id)), db)
        # Case IDs are unique across datasets, so any run tells where the case is.
        dataset = runs[0].run.dataset if runs else "pilot"
        packet = load_packet(tenant_id, case_id, CASE_DIRS[dataset])
        return CaseView(packet=packet, runs=tuple(runs))

    def review(
        self, tenant_id: str, run_id: str, decision: ReviewDecision, reason: str, reviewer: str
    ) -> Review:
        """Add a decision. An earlier one stays in the history."""
        target = self.run(tenant_id, run_id)
        values = {
            "run_id": run_id,
            "run_sha256": target.run_sha256,
            "decision": decision,
            "reason": reason.strip(),
            "reviewer": reviewer,
            "reviewed_at": f"{datetime.now(UTC):%Y-%m-%dT%H:%M:%SZ}",
        }
        try:
            Review.model_validate_json(json.dumps({"review_id": 0, **values}))
        except ValidationError as exc:
            raise DataError(f"invalid review\n{describe(exc)}") from exc
        with self._open() as db:
            names = ", ".join(values)
            marks = ", ".join("?" * len(values))
            row = db.execute(
                f"INSERT INTO reviews ({names}) VALUES ({marks})", tuple(values.values())
            )
            return Review.model_validate_json(json.dumps({"review_id": row.lastrowid, **values}))
