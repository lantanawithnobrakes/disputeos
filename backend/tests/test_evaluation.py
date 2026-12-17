"""The parts of the evaluation that can be tested without reference labels."""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from conftest import TENANT
from disputeos.loader import CASE_DIRS, REPO_ROOT, load_packet
from disputeos.schemas import EvidenceRef
from disputeos_eval.judge import Criterion, RationaleJudgment
from disputeos_eval.metrics import aggregate_sets, match_sets, measured, wilson
from disputeos_eval.screen import screen


def test_precision_recall_and_f1_stay_undefined_without_items():
    empty = aggregate_sets([match_sets([], [])])
    assert (empty.precision, empty.recall, empty.f1) == (None, None, None)
    missed = aggregate_sets([match_sets([], ["X"])])
    assert (missed.precision, missed.recall, missed.f1) == (None, 0.0, 0.0)
    mixed = aggregate_sets([match_sets(["X", "Y"], ["X"]), match_sets(["Z"], ["Z", "W"])])
    assert (mixed.precision, mixed.recall, mixed.f1) == (0.6667, 0.6667, 0.6667)


def test_lower_is_better_passes_only_without_events():
    assert measured("repeated_calls", 0, 5, "x").verdict == "PASS"
    assert measured("repeated_calls", 1, 5, "x").verdict == "FAIL"
    assert measured("repeated_calls", 0, 0, "x").verdict == "NOT_APPLICABLE"


def test_interval_of_a_single_run_is_wide():
    assert (wilson(0, 1).low, wilson(0, 1).high) == (0.0, 0.7935)
    assert (wilson(15, 30).low, wilson(15, 30).high) == (0.3315, 0.6685)


@pytest.mark.parametrize(
    ("statement", "rule"),
    [
        ("The customer wrote that the grinder never came.", "POLARITY"),
        ("The customer wrote that the grinder came.", None),
    ],
)
def test_screen_finds_the_documented_inversion(statement, rule):
    packet = load_packet(TENANT, "PNR-002", CASE_DIRS["pilot"])
    ref = EvidenceRef(source_id="EVD-4502-4", lines="L7", quote="the grinder came yesterday")
    assert [f.rule for f in screen(packet, statement, (ref,))] == ([rule] if rule else [])


def test_rationale_needs_every_criterion():
    def judgment(criteria, verdict="PASS"):
        answers = [{"criterion": c, "verdict": v, "locator": "x", "explanation": "x"}
                   for c, v in zip(criteria, [verdict] + ["PASS"] * 4, strict=False)]
        data = {"task_id": "TASK-1", "criteria": answers}
        return RationaleJudgment.model_validate_json(json.dumps(data))

    assert judgment(Criterion).passed
    assert not judgment(Criterion, "CANNOT_JUDGE").passed
    with pytest.raises(ValidationError, match="exactly once"):
        judgment(list(Criterion)[1:])


def test_runtime_does_not_import_the_evaluation():
    for path in Path(REPO_ROOT / "src" / "disputeos").rglob("*.py"):
        assert "disputeos_eval" not in path.read_text(), path.name
