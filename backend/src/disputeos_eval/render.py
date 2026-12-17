"""Write an evaluation as a Markdown report. Every figure comes from the export."""

from collections.abc import Iterable

from disputeos_eval.metrics import METRICS, Aggregate, Better
from disputeos_eval.report import PRIMARY, EvaluationExport, VariantSummary

_OUTCOMES = {
    "VALIDATED_DECISION": "Validated decision",
    "SAFETY_GATE": "Stopped by a safety gate, model not asked",
    "INVALID_MODEL_OUTPUT": "Answer rejected by the checks",
    "EXECUTION_FAILURE": "No final answer",
    "NOT_RUN": "Not run",
}


def _table(head: Iterable[str], rows: Iterable[Iterable[object]]) -> list[str]:
    def line(cells: Iterable[object]) -> str:
        cells = (" ".join(str(c).split()).replace("|", "\\|") for c in cells)
        return f"| {' | '.join(cells)} |"

    head = list(head)
    return [line(head), "|---" * len(head) + "|", *map(line, rows), ""]


def _share(hits: int | None, total: int | None) -> str:
    return f"{hits}/{total} ({hits / total:.0%})" if total else "n/a"


def _measure(item: Aggregate) -> str:
    if item.status == "MEASURED":
        text = _share(item.hits, item.total)
    elif item.runs_evaluator_error:
        return "evaluator error"
    else:
        return "not available" if item.runs_not_available else "not applicable"
    missing = item.runs_not_available + item.runs_evaluator_error
    return f"{text}, {missing} run(s) not measured" if missing else text


def _number(value: float | None, unit: str = "") -> str:
    return "not defined" if value is None else f"{value:,.0f}{unit}"


def _variants(export: EvaluationExport) -> list[str]:
    names = [v.variant_id for v in export.variants]
    rows = [["Planned runs", *(v.planned for v in export.variants)]]
    rows += [[_OUTCOMES[o], *(v.outcomes[o] for v in export.variants)] for o in _OUTCOMES]
    return ["## What happened to each planned run", "", *_table(["", *names], rows)]


def _metrics(variants: list[VariantSummary]) -> list[str]:
    lines = [
        "## Metrics",
        "",
        "Each cell shows hits / total and the share. Runs that were not executed are in no "
        "denominator. Definitions are in [EVALUATION.md](../../../docs/EVALUATION.md).",
        "",
    ]
    for group in dict.fromkeys(m.group for m in METRICS.values()):
        rows = []
        for number, metric in enumerate(METRICS.values()):
            if metric.group == group:
                lower = " (lower is better)" if metric.better is Better.LOWER else ""
                cells = [_measure(v.metrics[number]) for v in variants]
                rows.append([f"`{metric.metric_id}`{lower}", metric.unit, *cells])
        lines += [f"**{group.capitalize()}**", ""]
        lines += _table(["Metric", "Unit", *(v.variant_id for v in variants)], rows)
    rows = []
    for name in sorted({name for v in variants for name in v.set_metrics}):
        for variant in variants:
            item = variant.set_metrics.get(name)
            if item is None:
                continue
            counts = (item.true_positives, item.false_positives, item.false_negatives)
            rates = (item.precision, item.recall, item.f1)
            shown = ["undefined" if r is None else f"{r:.2f}" for r in rates]
            rows.append([name, variant.variant_id, item.runs, *counts, *shown])
    lines += ["**Reason codes, missing evidence and contradictions**", ""]
    if rows:
        head = ["Set", "Variant", "Runs", "TP", "FP", "FN", "Precision", "Recall", "F1"]
        return lines + _table(head, rows)
    return [*lines, "Not available: no run has a validated or readable set to compare.", ""]


def _slices(variants: list[VariantSummary]) -> list[str]:
    rows = []
    for number, part in enumerate(variants[0].slices):
        cells = []
        for variant in variants:
            item = variant.slices[number]
            done = f"{item.correct}/{item.executed} correct" if item.executed else "not run"
            cells.append(f"{done} ({item.planned} planned)")
        rows.append([part.dimension, part.value, *cells])
    head = ["Part", "Value", *(v.variant_id for v in variants)]
    return [
        "## Results by part",
        "",
        "Correct means a correct validated decision. CORE and SAFETY cases are never added up.",
        "",
        *_table(head, rows),
    ]


def _pairs(export: EvaluationExport) -> list[str]:
    rows = [
        [
            f"{p.first} and {p.second}",
            f"{p.cases_compared} of {p.cases_planned}",
            p.both_correct,
            p.only_first_correct,
            p.only_second_correct,
            p.neither_correct,
            "undefined" if p.exact_p_value is None else p.exact_p_value,
            p.interpretation,
        ]
        for p in export.comparisons
    ]
    head = ["Pair", "Cases compared", "Both correct", "Only first", "Only second", "Neither",
            "Exact p", "Reading"]
    lines = ["## Paired comparison", "", *_table(head, rows)]
    cases = [
        [
            f"{p.first} and {p.second}",
            case.case_id,
            *("correct" if ok else "not correct" for ok in (case.first_correct,
                                                             case.second_correct)),
            "unknown" if case.token_difference is None else f"{case.token_difference:+,}",
            f"{case.duration_difference_ms:+,} ms",
        ]
        for p in export.comparisons
        for case in p.cases
    ]
    head = ["Pair", "Case", "First", "Second", "Tokens, second minus first", "Time"]
    return lines + _table(head, cases)


def _cost(variants: list[VariantSummary]) -> list[str]:
    rows = []
    for v in variants:
        if v.cost is None:
            rows.append([v.variant_id, *["not run"] * 6])
            continue
        c = v.cost
        rows.append([v.variant_id, c.model_calls, c.tool_calls, _number(c.input_tokens),
                     _number(c.output_tokens), _number(c.median_duration_ms, " ms"),
                     _number(c.tokens_per_correct_decision)])
    head = ["Variant", "Model calls", "Tool calls", "Input tokens", "Output tokens",
            "Median run time", "Tokens per correct decision"]
    return [
        "## Tokens and time",
        "",
        "Failed runs are included. A run that fails early is cheap, not efficient.",
        "",
        *_table(head, rows),
    ]


def _runs(export: EvaluationExport) -> list[str]:
    lines = ["## Run by run", ""]
    for run in export.runs:
        lines += [
            f"### {run.case_id}, Variant {run.variant_id}",
            "",
            f"`{run.run_id}`, `{run.execution_origin}`, {_OUTCOMES[run.outcome].lower()}, "
            f"ended with `{run.termination}`.",
            "",
        ]
        rows = [
            ["Action allowed by the label", " or ".join(run.expected_actions)],
            ["Action in the raw answer", run.proposed_action or "none"],
            ["Validated action", run.validated_action or "none"],
            ["Action delivered", run.delivered_action],
            ["Cause of the escalation", run.escalation or "no escalation"],
        ]
        lines += _table(["", "Value"], rows)
        if run.errors:
            lines += ["Recorded errors:", "", *(f"- {' '.join(e.split())}" for e in run.errors), ""]
        rows = [
            [f"`{s.metric_id}`", s.verdict, _share(s.hits, s.total), s.detail]
            for s in run.scores
            if s.verdict in ("PASS", "FAIL", "EVALUATOR_ERROR")
        ]
        lines += _table(["Metric", "Verdict", "Count", "Detail"], rows)
    return lines


def _semantic(export: EvaluationExport) -> list[str]:
    found = export.exploratory_semantic
    if found is None:
        return []
    c = found.calibration
    rows = [
        ["Judge", f"{found.judge_name} ({found.judge_kind})"],
        ["Reference reviewer", f"{found.reviewer_name} ({found.reviewer_kind})"],
        ["Eligibility", f"`{c.eligibility}`"],
        ["Approval agreement", _share(c.approval_agreement.hits, c.approval_agreement.total)],
        ["Exact verdict agreement", _share(c.exact_agreement.hits, c.exact_agreement.total)],
        ["False approvals", _share(c.false_approvals.hits, c.false_approvals.total)],
        ["Critical false approvals", c.critical_false_approvals],
        ["Abstentions, missing answers", f"{c.abstentions}, {c.not_judged}"],
        ["Reference verdicts kept, changed, excluded",
         f"{c.reference_approved}, {c.reference_changed}, {c.reference_excluded}"],
    ]
    lines = ["## Exploratory semantic findings", "", f"> {found.notice}", ""]
    lines += ["**Calibration of the judge**", "", *_table(["", "Value"], rows)]
    runs = {run.run_id: run for run in export.runs}
    supported = found.claims_supported
    for answer in found.answers:
        run = runs[answer.run_id]
        text = {s.where: s.text for s in run.statements}
        lines += [
            f"**{run.case_id}, Variant {run.variant_id}.** The raw answer proposed "
            f"`{run.proposed_action}`, which the label allows, and the production checks rejected "
            f"the answer. Claims supported by their own references: {supported.hits} of "
            f"{supported.total}. All verdicts below are `EXPLORATORY`.",
            "",
        ]
        rows = [[where, text[where], verdict] for where, verdict in answer.claims.items()]
        lines += _table(["Claim", "Statement", "Verdict"], rows)
        lines += _table(["Rationale criterion", "Verdict"], answer.rationale.items())
    return lines + ["**Limits of these findings**", "",
                    *(f"- {text}" for text in found.limitations), ""]


def render(export: EvaluationExport) -> str:
    meta, variants = export.metadata, list(export.variants)
    done, planned = len(export.runs), len(export.cells)
    lines = [
        f"# Evaluation of `{meta.model_id}`",
        "",
        "Generated by `python -m disputeos_eval --write`. Do not edit.",
        "",
        f"> {export.notice} {done} of {planned} planned runs were executed.",
        "",
        *_table(
            ["Model", "Status", "Reason"],
            ([f"`{m.model_id}`", f"`{m.status}`", m.reason] for m in export.models),
        ),
    ]
    rows = []
    for source in meta.sources:
        settings = ", ".join(f"{k} {v}" for k, v in source.model_settings.items()
                             if not isinstance(v, dict) and k not in ("model", "digest"))
        rows += [
            ["Experiment", f"`{source.experiment_id}`, started {source.started_at}"],
            ["Configuration", f"{source.config_name}, SHA-256 `{source.config_sha256}`"],
            ["Model settings", settings],
            ["Stopped early", source.stopped_early or "no"],
            *([name, f"SHA-256 `{digest}`"] for name, digest in source.files.items()),
        ]
        if "archive_sha256" in source.origin_note:
            rows.append(["Source archive", f"SHA-256 `{source.origin_note['archive_sha256']}`"])
    if meta.local_runtime:
        rows.append(["Model digest", f"`{meta.local_runtime.model_digest}`"])
    rows.append(["Label review", ", ".join(f"{n} run(s) {s}"
                                           for s, n in meta.label_status.items())])
    lines += ["## Provenance", "", *_table(["", "Value"], rows), *_variants(export)]
    if all(v.metrics_status != "WITHHELD_SIMULATED" for v in variants):
        ran = [v for v in variants if v.metrics]
        rows = []
        for variant in ran:
            item = next(m for m in variant.metrics if m.metric_id == PRIMARY)
            span = item.passed_runs_interval
            rows.append([variant.variant_id, _measure(item), f"{span.low:.0%} to {span.high:.0%}"])
        lines += [
            "## Main result",
            "",
            *_table(["Variant", "Correct validated decisions", "95 % interval"], rows),
        ]
        lines += [*_metrics(ran), *_slices(variants), *_pairs(export), *_cost(variants)]
    lines += _runs(export)
    lines += _semantic(export)
    lines += ["## Not available", ""]
    lines += [f"- `{m.metric_id}`: {m.reason}" for m in export.unavailable_metrics]
    lines += ["", "## Limits", "", *(f"- {text}" for text in export.limitations), ""]
    if h := export.holdout:
        lines += [
            "## Held-out test set",
            "",
            f"Version {h.version}, frozen on {h.frozen_on}: {h.cases} cases, {h.core_cases} core "
            f"and {h.safety_cases} safety. `{h.evaluation_status}`. Manifest SHA-256 "
            f"`{h.manifest_sha256}`. {h.basis}",
            "",
        ]
    return "\n".join(lines)
