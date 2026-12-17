"""Command line access to cases, experiments, saved runs and human reviews.

Only ``review-label`` reads expected labels. Only ``probe-local`` and ``run-local`` can run
a model, and only one on this computer. ``run-real`` is disabled: no paid API is called.
"""

import argparse
import json
import sys
from pathlib import Path

from disputeos import local, otel
from disputeos.experiment import DEFAULT_CONFIG, SIMULATED_NOTE, load_config, replay, run_experiment
from disputeos.loader import CASE_DIRS, DataError, load_dataset, load_packet, resolve_ref
from disputeos.local import LOCAL_CONFIG, LocalConfig, load_local_config, run_local
from disputeos.pricing import usd
from disputeos.real import (
    REAL_NOTE,
    SMOKE_CONFIG,
    RealConfig,
    authorize,
    load_real_config,
    preflight,
    rehearsal,
    run_real,
)
from disputeos.replay import build_bundle
from disputeos.results import ExecutionOrigin, PresentationMode, RunView
from disputeos.runs import config_sha256
from disputeos.scenarios import SCRIPTED_NOTE, save_scenarios
from disputeos.schemas import CaseBundle, CasePacket, EvidenceRef
from disputeos.store import DEFAULT_DB, Review, ReviewDecision, Store
from disputeos.trace import Span, load_traces

DEMO_TENANT = "tenant_demo_shop"


def _print_records(title: str, records: tuple) -> None:
    if not records:
        return
    print(f"\n{title}")
    for record in records:
        values = record.model_dump(mode="json", exclude={"tenant_id", "case_id"}, exclude_none=True)
        print("  - " + " | ".join(f"{key}={value}" for key, value in values.items()))


def _print_packet(packet: CasePacket) -> None:
    case, dispute = packet.case, packet.case.dispute
    times = case.model_dump(mode="json")
    print(f"CASE {dispute.case_id}  [{dispute.category}]  SYNTHETIC DEMO DATA")
    print(f"  tenant:       {dispute.tenant_id}")
    print(f"  claim:        {dispute.claim_text}")
    print(f"  transaction:  {dispute.transaction_id}")
    print(f"  amount:       {dispute.disputed_amount_minor} {dispute.currency} (minor units)")
    print(f"  opened:       {times['dispute']['opened_at']}")
    print(f"  response due: {times['dispute']['response_due_at'] or 'UNKNOWN'}")
    print(f"  snapshot at:  {times['snapshot_at']}")
    _print_records("ORDERS", case.orders)
    _print_records("PAYMENT EVENTS", case.payment_events)
    _print_records("SHIPMENT EVENTS", case.shipment_events)
    _print_records("SUBSCRIPTION EVENTS", case.subscription_events)
    print("\nSOURCES")
    for doc in case.documents:
        print(f"\n  {doc.evidence_id}  {doc.document_type}  {doc.locator}")
        for number, line in enumerate(doc.content.splitlines(), start=1):
            print(f"    L{number:<3} {line}")
    print("\nAPPLICABLE POLICY")
    for card in packet.policy_cards:
        print(f"  {card.policy_id} v{card.version} [{card.label}]: {card.rule_text}")


def _print_refs(case: CaseBundle, refs: tuple[EvidenceRef, ...]) -> None:
    for ref in refs:
        print(f"     [{ref.source_id} {ref.field or ref.lines}] {resolve_ref(case, ref)}")


def _review_label(case: CaseBundle, dataset: str) -> None:
    # Imported here so that the runtime commands never load label code.
    from disputeos.labels import load_dataset_labels

    label = load_dataset_labels(dataset)[case.dispute.case_id]
    print("REVIEW ONLY: expected label, never part of runtime context")
    print(f"CASE {label.case_id}  family={label.scenario_family}  split={label.split}")
    print(f"  expected action: {label.expected_action}")
    print(f"  allowed actions: {', '.join(label.allowed_actions)}")
    print(f"  escalation:      {', '.join(label.escalation_codes) or 'none'}")
    print(f"  critical flags:  {', '.join(label.critical_flags) or 'none'}")
    print(f"  status:          {label.review_status}, proposed by {label.proposed_by}")
    for title, steps in (
        ("RATIONALE", [(s.statement, s.refs) for s in label.rationale]),
        ("EXPECTED CONFLICTS", [(c.description, c.refs) for c in label.expected_conflicts]),
    ):
        if steps:
            print(f"\n{title}")
        for number, (text, refs) in enumerate(steps, start=1):
            print(f"  {number}. {text}")
            _print_refs(case, refs)
    if label.expected_missing:
        print("\nEXPECTED MISSING EVIDENCE")
        for item in label.expected_missing:
            print(f"  - {item.requirement_id}: {item.note}")
    print(f"\nWHY NOT ANOTHER ACTION\n  {label.why_not_other_actions}")


def _print_run(view: RunView) -> None:
    run, result = view.run, view.run.result
    print(SIMULATED_NOTE if run.execution_origin is ExecutionOrigin.SIMULATED else REAL_NOTE)
    print(f"RUN {run.run_id}  case={run.case_id}  variant={run.variant_id} {run.variant_version}")
    print(f"  origin: {run.execution_origin}   shown as: {view.presentation_mode}")
    print(f"  model:  {run.model_id}   prompt: {run.prompt_version}")
    if run.local_runtime is not None:
        r = run.local_runtime
        print(f"  local:  {run.provider} {r.server_version}, {r.quantization}, "
              f"context {r.context_tokens}, digest {r.model_digest[:12]}")
    print(f"  decided by: {run.decision_source}   validation: {result.validation_status}")
    print(f"  decision origin: {run.decision_origin}   model calls: {len(run.attempts)}")
    print(f"  recommendation: {result.recommended_action}")
    for code in result.reason_codes:
        print(f"  reason: {code}")
    print("  HUMAN REVIEW REQUIRED")
    case = load_packet(run.tenant_id, run.case_id, CASE_DIRS[run.dataset]).case
    for number, claim in enumerate(result.claims, start=1):
        print(f"  {number}. {claim.statement}")
        _print_refs(case, claim.evidence_refs)
    if run.ledger is not None:
        print(f"  EVIDENCE LEDGER ({run.ledger.policy_id})")
        for entry in run.ledger.entries:
            print(f"    {entry.requirement_id} {entry.status:<12} {entry.origin:<13} "
                  f"{entry.explanation}")
            if entry.is_dispute:
                print(f"      disputes the records: {entry.replaces.status}")
            _print_refs(case, entry.evidence_refs)
    for title, texts in (("issue", run.issues), ("next", result.next_actions)):
        for text in texts:
            print(f"  {title}: {text}")


def _print_trace(trace: tuple[Span, ...]) -> None:
    run = trace[0]
    print(SIMULATED_NOTE if run.execution_origin is ExecutionOrigin.SIMULATED else REAL_NOTE)
    print(f"RUN {run.run_id}  case={run.case_id}  variant={run.variant_id}  model={run.model_id}")
    for span in trace[1:]:
        if span.kind == "MODEL_CALL":
            used = span.usage.model_dump_json() if span.usage else "unknown"
            text = f"turn {span.turn}  model call {span.attempt}: {span.outcome}  tokens: {used}"
            text += f"  cost: {usd(span.cost.charged_microusd)} USD" if span.cost else ""
            text += f"  ({span.error})" if span.error else ""
        elif span.kind == "TOOL_CALL":
            outcome = span.error or f"{len(span.returned_ids)} record(s)"
            text = f"    {span.tool} {span.arguments} -> {outcome}"
        elif span.kind == "ASSESSMENT":
            changes = [f"{c.requirement_id} {c.before or 'new'} -> {c.after}" for c in span.changes]
            text = f"    {span.origin} assessment: {', '.join(changes)}"
            codes = ", ".join(t.code for t in span.triggers)
            text += f"  triggers: {codes}" if codes else ""
        elif span.kind == "DECISION":
            codes = ", ".join(f"{t.code} ({t.origin})" for t in span.triggers) or "no triggers"
            text = f"    policy decision: {span.action}, {span.origin}; {codes}"
            text += f"; the model said {span.model_action}"
        else:
            text = "    checks: " + ("; ".join(span.issues) or "passed")
        print(f"{span.sequence:>4}  {text}")
    print(f"  stopped by: {run.termination}   decided by: {run.decision_source}")
    print("  HUMAN REVIEW REQUIRED")


def _print_review(review: Review) -> None:
    when = review.model_dump(mode="json")["reviewed_at"]
    print(f"  REVIEW {review.review_id}: {review.decision} by {review.reviewer} at {when}")
    print(f"    reason: {review.reason}")


def _print_history(store: Store, args: argparse.Namespace) -> None:
    view = store.case(args.tenant, args.case_id)
    if args.json:
        print(view.model_dump_json(indent=2))
        return
    dispute = view.packet.case.dispute
    print(f"CASE {dispute.case_id}  [{dispute.category}]  SYNTHETIC DEMO DATA")
    for item in view.runs:
        print()
        _print_run(RunView(presentation_mode=PresentationMode.REPLAY, run=item.run))
        for review in item.reviews:
            _print_review(review)
        if not item.reviews:
            print("  NOT REVIEWED YET")
    if not view.runs:
        print("  no saved run")


def _print_preflight(config: RealConfig) -> bool:
    checks = preflight(config)
    runs = len(config.case_ids) * len(config.variants)
    print("PREFLIGHT  no call is made")
    for check in checks:
        print(f"  {'ok  ' if check.passed else 'FAIL'}  {check.name}: {check.detail}")
    print(f"  plan: {runs} runs, {config.llm.model}, effort {config.llm.effort}")
    print(f"  limits: {config.max_cost_usd} USD, {config.max_experiment_calls} calls, "
          f"{config.max_experiment_tokens} tokens")
    for variant, (calls, tokens) in rehearsal(config).items():
        print(f"  rehearsal of {variant}: {calls} calls, at most {tokens} input tokens")
    print("  The limit is an estimate on this side. Set a spending limit with the provider too.")
    print(f"  configuration SHA-256: {config_sha256(config)}")
    return all(check.passed for check in checks)


def _check_local(config: LocalConfig, probing: bool, evidence: Path | None = None) -> int:
    print(f"LOCAL  {config.llm.model} at {config.llm.endpoint}, no external service")
    checks = local.preflight(config)
    if probing and all(check.passed for check in checks):
        exchanges: list[dict] = []
        try:
            checks += local.probe(config, exchanges=None if evidence is None else exchanges)
        finally:  # Keep what was seen even if the probe is interrupted.
            if evidence is not None:
                _write_new(evidence, json.dumps({"exchanges": exchanges}, indent=1) + "\n")
    for check in checks:
        mark = "ok  " if check.passed else "FAIL" if check.blocking else "DIAG"
        print(f"  {mark}  {check.name}: {check.detail}")
    print(f"  configuration SHA-256: {config_sha256(config)}")
    return 0 if all(check.passed for check in checks if check.blocking) else 1


def _write_new(path: Path, text: str) -> None:
    try:
        with path.open("x", encoding="utf-8", newline="\n") as file:
            file.write(text)
    except OSError as exc:
        raise DataError(f"{path.name}: cannot be written ({type(exc).__name__})") from exc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="disputeos", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    listing = commands.add_parser("list", help="list the cases of a dataset (no labels)")
    inspect = commands.add_parser("inspect", help="show one case with its sources (no labels)")
    inspect.add_argument("--json", action="store_true", help="print the exact runtime packet")
    review = commands.add_parser("review-label", help="REVIEW ONLY: show the expected label")
    for command in (inspect, review):
        command.add_argument("case_id")
        command.add_argument("--tenant", default=DEMO_TENANT)
    for command in (listing, inspect, review):
        command.add_argument("--dataset", choices=CASE_DIRS, default="pilot")
    run = commands.add_parser("run", help="run an offline experiment with the fake adapter")
    run.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    run.add_argument("--out", type=Path, help="new output directory")
    show = commands.add_parser("show-run", help="replay one saved run")
    show.add_argument("runs_file", type=Path)
    show.add_argument("case_id")
    show.add_argument("--variant", choices=("A", "B", "C"))
    trace = commands.add_parser("show-trace", help="show the steps of saved agent runs")
    trace.add_argument("traces_file", type=Path)
    trace.add_argument("case_id")
    scripted = commands.add_parser("run-scenarios", help="run the hand-written agent scripts")
    scripted.add_argument("--variant", choices=("B", "C"), default="B")
    scripted.add_argument("--out", type=Path, required=True, help="new output directory")
    check = commands.add_parser("preflight", help="check a real-run config without any call")
    real = commands.add_parser("run-real", help="paid model; disabled while the budget is USD 0")
    for command in (check, real):
        command.add_argument("--config", type=Path, default=SMOKE_CONFIG)
    real.add_argument("--authorize", metavar="SHA256", required=True,
                      help="the configuration SHA-256 printed by preflight")
    real.add_argument("--out", type=Path, help="new output directory")
    local_commands = (
        commands.add_parser("preflight-local", help="check the local model server"),
        commands.add_parser("probe-local", help="test what the local model can do"),
        commands.add_parser("run-local", help="run the smoke test with the local model"),
    )
    for command in local_commands:
        command.add_argument("--config", type=Path, default=LOCAL_CONFIG)
    local_commands[1].add_argument(
        "--evidence", type=Path, help="new JSON file for every probe request and answer"
    )
    local_commands[2].add_argument("--out", type=Path, help="new output directory")
    local_commands[2].add_argument(
        "--evidence", type=Path, help="new JSON Lines file for every request and raw answer"
    )
    export = commands.add_parser("export-traces", help="export saved traces for Arize Phoenix")
    export.add_argument("run_dir", type=Path)
    target = export.add_mutually_exclusive_group(required=True)
    target.add_argument("--out", type=Path, help="new OTLP JSON file")
    target.add_argument("--send", action="store_true", help="send to Phoenix on this computer")
    export.add_argument("--endpoint", default=otel.PHOENIX_ENDPOINT)
    bundle = commands.add_parser("export-replay", help="write one file for a static replay page")
    bundle.add_argument("run_dir", type=Path)
    bundle.add_argument("--out", type=Path, required=True, help="new JSON file")
    save = commands.add_parser("import-runs", help="store saved runs for human review")
    save.add_argument("run_dir", type=Path)
    history = commands.add_parser("history", help="show a case with its runs and reviews")
    history.add_argument("case_id")
    history.add_argument("--json", action="store_true", help="print the data for an interface")
    decide = commands.add_parser("review-run", help="record a human decision about a run")
    decide.add_argument("run_id")
    decide.add_argument("--decision", choices=[d.value for d in ReviewDecision], required=True)
    decide.add_argument("--reason", required=True)
    decide.add_argument("--reviewer", required=True, help="an ID, not a login")
    for command in (save, history, decide):
        command.add_argument("--db", type=Path, default=DEFAULT_DB)
    for command in (history, decide):
        command.add_argument("--tenant", default=DEMO_TENANT)
    args = parser.parse_args(argv)

    try:
        if args.command == "list":
            for case_id, bundle in load_dataset(CASE_DIRS[args.dataset]).items():
                d = bundle.dispute
                print(f"{case_id}  {d.category:<23} {d.disputed_amount_minor:>6} {d.currency}")
            return 0
        if args.command == "run":
            saved_to = run_experiment(load_config(args.config), args.out)
            print(f"{SIMULATED_NOTE}\nsaved to {saved_to}")
            return 0
        if args.command == "show-run":
            _print_run(replay(args.runs_file, args.case_id, args.variant))
            return 0
        if args.command == "show-trace":
            found = [t for t in load_traces(args.traces_file).values()
                     if t[0].case_id == args.case_id]
            if not found:
                raise DataError(f"{args.traces_file.name}: no trace for case {args.case_id!r}")
            for trace_of_run in found:
                _print_trace(trace_of_run)
            return 0
        if args.command == "run-scenarios":
            print(f"{SCRIPTED_NOTE}\nsaved to {save_scenarios(args.out, args.variant)}")
            return 0
        if args.command == "preflight":
            return 0 if _print_preflight(load_real_config(args.config)) else 1
        if args.command == "run-real":
            config = load_real_config(args.config)
            print(f"saved to {run_real(config, authorize(config, args.authorize), args.out)}")
            return 0
        if args.command in ("preflight-local", "probe-local"):
            probing = args.command == "probe-local"
            evidence = args.evidence if probing else None
            return _check_local(load_local_config(args.config), probing, evidence)
        if args.command == "run-local":
            config = load_local_config(args.config)
            saved_to = run_local(config, args.out, evidence=args.evidence)
            print(f"saved to {saved_to}\nexternal API charge: 0.00 USD")
            return 0
        if args.command == "export-traces":
            payload = otel.export_directory(args.run_dir)
            if args.send:
                otel.send(payload, args.endpoint)
                print(f"sent to {args.endpoint}")
            else:
                _write_new(args.out, json.dumps(payload, indent=1) + "\n")
                print(f"saved to {args.out}")
            return 0
        if args.command == "export-replay":
            content = build_bundle(args.run_dir)
            _write_new(args.out, content.model_dump_json() + "\n")
            print(f"{content.notice}\nsaved to {args.out}")
            return 0
        if args.command == "import-runs":
            print(f"{Store(args.db).import_directory(args.run_dir)} new run(s) stored")
            return 0
        if args.command == "history":
            _print_history(Store(args.db), args)
            return 0
        if args.command == "review-run":
            decision = ReviewDecision(args.decision)
            _print_review(
                Store(args.db).review(
                    args.tenant, args.run_id, decision, args.reason, args.reviewer
                )
            )
            return 0
        packet = load_packet(args.tenant, args.case_id, CASE_DIRS[args.dataset])
        if args.command == "review-label":
            _review_label(packet.case, args.dataset)
        elif args.json:
            print(packet.model_dump_json(indent=2))
        else:
            _print_packet(packet)
    except DataError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0
