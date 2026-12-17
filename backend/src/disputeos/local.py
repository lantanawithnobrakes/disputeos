"""Runs with a local model: configuration, preflight, a compatibility probe and execution.

Everything here talks to a model server on this computer and to nothing else. It needs no
key and costs nothing to an external service. The computer, its electricity and the time
it takes are not free, and they are not estimated.
"""

import hashlib
import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Annotated

from pydantic import Field, ValidationError, model_validator

from disputeos.budget import Budget
from disputeos.experiment import execute, load_runs
from disputeos.llm import (
    FinishReason,
    LLMError,
    LLMRejected,
    LLMRequest,
    LLMResponse,
    ToolReply,
    ToolSpec,
    ToolTurn,
)
from disputeos.loader import (
    CASE_DIRS,
    REPO_ROOT,
    DataError,
    describe,
    load_packet,
    load_policies,
    read_text,
)
from disputeos.ollama_adapter import (
    LocalModel,
    OllamaLLM,
    Transport,
    call,
    is_cloud_name,
    loopback,
)
from disputeos.prompt import build_prompt
from disputeos.real import REAL_NOTE, TRANSPORT_NOTE, Check, Variant, _code_sha256
from disputeos.results import (
    DecisionSource,
    ExecutionOrigin,
    ModelAnalysis,
    RunRecord,
    Termination,
    ValidationStatus,
)
from disputeos.runs import Outcome, check_prompt_version, judge_answer, stopped_by_gate
from disputeos.safety import escalation_gate
from disputeos.schemas import CaseBundle, CasePacket, Identifier, Model, RecommendedAction
from disputeos.trace import load_traces

LOCAL_CONFIG = REPO_ROOT / "evaluations" / "configs" / "smoke_test_local.json"
_ADMIN_TIMEOUT_S = 30.0
_COST_NOTE = (
    "No external API is called. The computer, electricity and time used are not free and "
    "are not estimated."
)


class LocalConfig(Model):
    """Everything that decides what a local run does."""

    name: Identifier
    dataset: Annotated[str, Field(pattern=r"^(pilot|development|challenge)$")]
    tenant_id: Identifier
    case_ids: Annotated[tuple[Identifier, ...], Field(min_length=1)]
    llm: LocalModel
    max_experiment_tokens: Annotated[int, Field(gt=0)]
    max_experiment_calls: Annotated[int, Field(gt=0)]
    variants: Annotated[tuple[Variant, ...], Field(min_length=1)]

    @model_validator(mode="after")
    def _is_runnable(self) -> "LocalConfig":
        for name, items in (
            ("case_ids", self.case_ids),
            ("variants", [v.variant_id for v in self.variants]),
        ):
            if len(set(items)) != len(items):
                raise ValueError(f"duplicate entry in {name}")
        if any(v.max_output_tokens >= self.llm.num_ctx for v in self.variants):
            raise ValueError("the output limit must leave room for input in the context window")
        return self


def load_local_config(path: Path = LOCAL_CONFIG) -> LocalConfig:
    try:
        return LocalConfig.model_validate_json(read_text(path))
    except ValidationError as exc:
        raise DataError(f"{path.name}: invalid local-run config\n{describe(exc)}") from exc


def _packets(config: LocalConfig) -> list[CasePacket]:
    cases_dir = CASE_DIRS[config.dataset]
    return [load_packet(config.tenant_id, case_id, cases_dir) for case_id in config.case_ids]


# --- Preflight ------------------------------------------------------------------------


def _server_checks(llm: LocalModel, send: Transport) -> list[tuple[str, bool, str]]:
    def ask(method: str, path: str, body: dict | None = None) -> dict:
        return call(send, method, path, body, _ADMIN_TIMEOUT_S)

    try:
        version = ask("GET", "/api/version").get("version")
    except LLMError as exc:
        return [("Server", False, f"no local model server answers ({exc.note or 'timeout'})")]
    results = [
        ("Server", version == llm.server_version, f"needs {llm.server_version}, found {version}")
    ]
    try:
        cloud = ask("GET", "/api/status").get("cloud") or {}
        off = cloud.get("disabled") is True
        results.append(
            ("Cloud", off, "disabled" if off else "not disabled: set OLLAMA_NO_CLOUD=1")
        )
        listed = ask("GET", "/api/tags").get("models") or []
        found = next((m for m in listed if m.get("name") == llm.model), None)
        if found is None:
            results.append(("Model", False, f"{llm.model} is not installed"))
            return results
        remote = found.get("remote_model") or found.get("remote_host") or is_cloud_name(llm.model)
        quantization = (found.get("details") or {}).get("quantization_level")
        results += [
            ("Model", not remote, "runs elsewhere" if remote else "installed on this computer"),
            (
                "Digest",
                found.get("digest") == llm.digest,
                f"needs {llm.digest[:12]}, found {str(found.get('digest'))[:12]}",
            ),
            (
                "Quantization",
                quantization == llm.quantization,
                f"needs {llm.quantization}, found {quantization}",
            ),
        ]
        shown = ask("POST", "/api/show", {"model": llm.model})
    except LLMError as exc:
        results.append(("Server answers", False, exc.note or "timeout"))
        return results
    capabilities = shown.get("capabilities") or []
    longest = next(
        (
            v
            for k, v in (shown.get("model_info") or {}).items()
            if k.endswith(".context_length")
        ),
        0,
    )
    results += [
        ("Tool calling", "tools" in capabilities, f"model reports {sorted(capabilities)}"),
        ("Context", longest >= llm.num_ctx, f"needs {llm.num_ctx}, model allows {longest}"),
    ]
    return results


def preflight(config: LocalConfig, transport: Transport | None = None) -> tuple[Check, ...]:
    """Check the case list and the local server. Nothing is generated and nothing leaves."""
    gated = [p.case.dispute.case_id for p in _packets(config) if escalation_gate(p) is not None]
    try:
        for variant in config.variants:
            check_prompt_version(variant)
        prompt_problem = None
    except ValueError as exc:
        prompt_problem = str(exc)
    results = [
        ("Prompt version", prompt_problem is None, prompt_problem or "matches the code"),
        ("Cases", not gated, f"stopped by a gate: {gated}" if gated else "all reach the model"),
        *_server_checks(config.llm, transport or loopback(config.llm.endpoint)),
    ]
    return tuple(Check(name=n, passed=p, detail=d) for n, p, d in results)


# --- Compatibility probe ----------------------------------------------------------------

_PROBE_TOOL = ToolSpec(
    name="get_receipt",
    description="Return the receipt for one order.",
    input_schema={
        "type": "object",
        "properties": {"order_id": {"type": "string"}},
        "required": ["order_id"],
        "additionalProperties": False,
    },
)
_PROBE_TASK = "You check made-up shop records. Use a tool when you need a fact you lack."


def _probe_request(**changes: object) -> LLMRequest:
    values = {
        "system": _PROBE_TASK,
        "user": "Was order A-17 paid? The receipt is only available through the tool.",
        "output_schema": {
            "type": "object",
            "properties": {"paid": {"type": "boolean"}, "amount_minor": {"type": "integer"}},
            "required": ["paid", "amount_minor"],
            "additionalProperties": False,
        },
        "max_output_tokens": 1024,
        "timeout_s": 600.0,
    }
    return LLMRequest(**{**values, **changes})


_PROBE_SNAPSHOT = "2026-11-20T09:00:00Z"
_PROBE_DOCUMENTS = (
    (
        "EVD-PROBE-1",
        "ORDER_CONFIRMATION",
        "Order and payment record",
        "Order ORD-PROBE-1: 1 x desk lamp, 39.00 EUR, to delivery address ADDR-P1.\n"
        "Promised delivery by 2026-11-09T23:59:59Z.\n"
        "Charge TXN-PROBE-1 was captured and settled.\n",
    ),
    (
        "EVD-PROBE-2",
        "CARRIER_TRACKING",
        "Carrier tracking export",
        "Shipment SHP-PROBE-1 for order ORD-PROBE-1.\n"
        "2026-11-03T08:00:00Z label created.\n"
        "2026-11-04T17:30:00Z in transit at the regional hub.\n"
        "No later scan is recorded in this export.\n",
    ),
)


def probe_packet() -> CasePacket:
    """A small made-up case with records and document lines that an answer can cite.

    It is not a benchmark case, and nothing here says what a good answer is.
    """
    scope = {"tenant_id": "tenant_probe", "case_id": "PROBE-1"}
    order = {**scope, "order_id": "ORD-PROBE-1"}
    money = {"amount_minor": 3900, "currency": "EUR"}
    payments = [
        {
            **order, **money, "event_id": event_id, "transaction_id": "TXN-PROBE-1",
            "event_type": event_type, "occurred_at": at, "related_event_id": related,
            "source_id": "EVD-PROBE-1",
        }
        for event_id, event_type, at, related in (
            ("PEV-PROBE-1", "CAPTURE", "2026-11-03T07:00:00Z", None),
            ("PEV-PROBE-2", "SETTLEMENT", "2026-11-04T02:00:00Z", "PEV-PROBE-1"),
        )
    ]  # fmt: skip
    shipments = [
        {
            **order, "event_id": event_id, "shipment_id": "SHP-PROBE-1",
            "event_type": event_type, "occurred_at": at, "address_token": "ADDR-P1",
            "source_id": "EVD-PROBE-2",
        }
        for event_id, event_type, at in (
            ("SEV-PROBE-1", "LABEL_CREATED", "2026-11-03T08:00:00Z"),
            ("SEV-PROBE-2", "IN_TRANSIT", "2026-11-04T17:30:00Z"),
        )
    ]  # fmt: skip
    documents = [
        {
            **scope, "evidence_id": evidence_id, "document_type": kind, "title": title,
            "content": text, "locator": f"documents/{evidence_id}.md",
            "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
            "created_at": "2026-11-19T10:00:00Z",
        }
        for evidence_id, kind, title, text in _PROBE_DOCUMENTS
    ]  # fmt: skip
    bundle = {
        "snapshot_at": _PROBE_SNAPSHOT,
        "dispute": {
            **scope, **money, "category": "PRODUCT_NOT_RECEIVED",
            "claim_text": "The desk lamp I ordered has not arrived.",
            "transaction_id": "TXN-PROBE-1", "disputed_amount_minor": 3900,
            "opened_at": "2026-11-18T08:00:00Z", "response_due_at": "2026-12-02T23:59:59Z",
            "status": "NEW",
        },
        "orders": [
            {
                **order, **money, "customer_token": "CUST-PROBE",
                "item_summary": "1 x desk lamp", "ordered_at": "2026-11-02T12:00:00Z",
                "promised_delivery_by": "2026-11-09T23:59:59Z",
                "delivery_address_token": "ADDR-P1", "source_id": "EVD-PROBE-1",
            }
        ],
        "payment_events": payments,
        "shipment_events": shipments,
        "subscription_events": [],
        "documents": documents,
    }  # fmt: skip
    del bundle["dispute"]["amount_minor"]  # A dispute calls it disputed_amount_minor.
    case = CaseBundle.model_validate_json(json.dumps(bundle))
    cards = tuple(c for c in load_policies() if c.category == case.dispute.category)
    return CasePacket(case=case, policy_cards=cards)


def _analysis_request(packet: CasePacket, limits: Variant) -> LLMRequest:
    """The request Variant A would send for this case: same instructions, data and schema."""
    prompt = build_prompt(packet)
    return LLMRequest(
        system=prompt.system,
        user=prompt.user,
        output_schema=prompt.output_schema,
        max_output_tokens=limits.max_output_tokens,
        timeout_s=limits.timeout_s,
    )


def _recorded(send: Transport, keep: Callable[[dict], None]) -> Transport:
    """Keep every request and answer as evidence. All case data is made up."""

    def exchange(method: str, path: str, body: dict | None, timeout: float) -> tuple[int, dict]:
        entry = {"method": method, "path": path, "request": body}
        try:
            status, data = send(method, path, body, timeout)
            entry |= {"status": status, "response": data}
            return status, data
        except BaseException as exc:
            entry["error"] = type(exc).__name__
            raise
        finally:
            keep(entry)

    return exchange


# Rules that the grammar built from the output schema cannot enforce: conditions across
# fields, and string patterns (the server says it accepts any string for one of them).
_BEYOND_THE_GRAMMAR = frozenset({"value_error", "string_pattern_mismatch"})


def _has_inside(places: list[tuple], outer: tuple) -> bool:
    return any(len(p) > len(outer) and p[: len(outer)] == outer for p in places)


def _shape_problem(response: LLMResponse) -> str | None:
    """Why structured output did not work at all. What the answer says is not judged here."""
    if response.finish_reason is not FinishReason.COMPLETE:
        return f"no complete answer: {response.finish_reason}"
    try:
        ModelAnalysis.model_validate_json(response.text)
    except ValidationError as exc:
        errors = exc.errors()
        places = [error["loc"] for error in errors]
        wrong = {
            error["type"]
            for error in errors
            # A list whose items were rejected is also reported as too short.
            if not (error["type"] == "too_short" and _has_inside(places, error["loc"]))
        }
        wrong = sorted(wrong - _BEYOND_THE_GRAMMAR)
        if wrong:
            return f"the answer does not have the required shape ({', '.join(wrong)})"
    return None


def probe(
    config: LocalConfig,
    transport: Transport | None = None,
    exchanges: list[dict] | None = None,
) -> tuple[Check, ...]:
    """Ask the installed model for each thing the variants rely on. Made-up data only.

    Blocking checks say whether the runs can work at all. The quality diagnostic says how
    good one answer was. It stops nothing: that is what the runs measure.
    """
    llm = config.llm
    send = transport or loopback(llm.endpoint)
    if exchanges is not None:
        send = _recorded(send, exchanges.append)
    client = OllamaLLM(llm, send)
    results: list[tuple[str, bool, str]] = []
    quality = (False, "not assessed: no answer to judge")

    def step(name: str, test: Callable[[], tuple[bool, str]]) -> None:
        try:
            passed, detail = test()
        except LLMError as exc:
            passed, detail = False, f"{type(exc).__name__}: {exc.note or 'no detail'}"
        except (ValueError, ValidationError) as exc:
            passed, detail = False, f"answer does not fit the schema ({type(exc).__name__})"
        results.append((name, passed, detail))

    def analysis() -> tuple[bool, str]:
        nonlocal quality
        # The answer is judged exactly as a run's answer is, with every check.
        packet, outcome = probe_packet(), Outcome()
        if stopped_by_gate(packet, outcome):
            return False, f"the probe case was stopped by a safety gate: {outcome.code}"
        response = client.complete(_analysis_request(packet, config.variants[0]))
        judge_answer(packet, response, outcome)
        if outcome.validation is ValidationStatus.PASSED:
            quality = (True, "valid, every reference resolves")
        else:
            quality = (False, f"{outcome.termination}: {'; '.join(outcome.issues)}")
        problem = _shape_problem(response)
        if problem:
            return False, problem
        return True, f"a complete answer in the required shape; {_measured(response)}"

    def tools() -> tuple[bool, str]:
        request = _probe_request(tools=(_PROBE_TOOL,))
        first = client.complete(request)
        if not first.tool_calls:
            return False, "answered without calling the tool"
        asked = first.tool_calls[0]
        arguments = json.loads(asked.arguments)
        if asked.name != _PROBE_TOOL.name or arguments != {"order_id": "A-17"}:
            return False, "called another tool or passed other arguments"
        turn = ToolTurn(
            text=first.text,
            tool_calls=first.tool_calls,
            replies=tuple(
                ToolReply(
                    call_id=c.call_id,
                    content='{"order_id": "A-17", "paid": true, "amount_minor": 4200}',
                    is_error=False,
                )
                for c in first.tool_calls
            ),
            opaque=first.opaque,
        )
        final = client.complete(request.model_copy(update={"turns": (turn,)}))
        if final.tool_calls:
            return False, "called the tool again instead of answering"
        answer = json.loads(final.text)
        used = answer == {"paid": True, "amount_minor": 4200}
        return used, f"used the result; {_measured(final)}" if used else "ignored the result"

    def combined() -> tuple[bool, str]:
        request = _probe_request(tools=(_PROBE_TOOL,))
        body = client.body(request, tools=True) | {"format": request.output_schema}
        message = call(send, "POST", "/api/chat", body, request.timeout_s).get("message") or {}
        called = bool(message.get("tool_calls"))
        return True, f"tool {'still called' if called else 'NOT called'} (the adapter avoids this)"

    def overflow() -> tuple[bool, str]:
        body = client.body(_probe_request(user="record " * 6000, max_output_tokens=16), tools=False)
        body["options"]["num_ctx"] = 2048
        try:
            data = call(send, "POST", "/api/chat", body, 600.0)
        except LLMError as exc:
            return True, f"refused: {exc.note}"
        return False, f"answered after reading {data.get('prompt_eval_count')} tokens: truncated"

    def counting() -> tuple[bool, str]:
        request = _probe_request()
        first, second = client.complete(request), client.complete(request)
        if first.usage is None or second.usage is None:
            return False, "no token counts"
        same = first.usage.input_tokens == second.usage.input_tokens
        counts = f"{first.usage.input_tokens} then {second.usage.input_tokens}"
        return same, f"input tokens {counts}, cached {second.usage.cache_read_tokens}"

    step("Analysis schema", analysis)
    step("Tool round trip", tools)
    step("Schema with tools (for information)", combined)
    step("Too long a prompt is refused", overflow)
    step("Repeated prompt is counted in full", counting)
    diagnostic = Check(
        name="Analysis quality (diagnostic)",
        passed=quality[0],
        detail=quality[1],
        blocking=False,
    )
    return (*(Check(name=n, passed=p, detail=d) for n, p, d in results), diagnostic)


def _measured(response: object) -> str:
    usage, timing = response.usage, response.timing
    parts = []
    if usage is not None:
        parts.append(f"{usage.input_tokens} in, {usage.output_tokens} out")
    if timing is not None and timing.generation_ms is not None:
        parts.append(f"load {timing.load_ms} ms, generation {timing.generation_ms} ms")
    return "; ".join(parts) or "no counts"


# --- Outcomes of saved runs ------------------------------------------------------------

_UNUSABLE_ANSWER = (Termination.INVALID_ANSWER, Termination.MODEL_REFUSED)
_ISSUE_KINDS = (  # The first pattern that matches names the problem.
    (
        "business_policy",
        re.compile(
            "is not a trigger|unknown requirement|is needed for|requires ESCALATE|"
            "policy reference|NO_APPLICABLE|reason_codes|draft response"
        ),
    ),
    (
        "evidence_or_quotation",
        re.compile(
            "does not resolve|has no field|is not a document|has no lines|quoted text|"
            "needs a quote|not in the cited sources|restate one source|evidence_refs|"
            "exactly one of|'quote' is only valid"
        ),
    ),
    ("wording", re.compile("unsafe wording")),
)


def _issues_by_kind(issues: tuple[str, ...]) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {name: [] for name, _ in _ISSUE_KINDS} | {"other": []}
    for issue in issues:
        found[next((n for n, p in _ISSUE_KINDS if p.search(issue)), "other")].append(issue)
    return found


def _proposed_action(raw: str | None) -> str | None:
    """The action in the model's own answer, also where that answer was rejected."""
    try:
        action = json.loads(raw)["recommended_action"]
    except (TypeError, ValueError, KeyError):
        return None
    return action if isinstance(action, str) else None


def outcomes(folder: Path) -> list[dict]:
    """One row per saved run, from its record and its trace. Nothing is scored.

    A fail-safe escalation is named after its cause, so that it never passes for a
    decision, whatever its final action is.
    """
    traces = load_traces(folder / "traces.jsonl")
    rows = []
    for run in load_runs(folder / "runs.jsonl"):
        trace = traces[run.run_id]
        termination = trace[0].termination
        calls = [s for s in trace if s.kind == "MODEL_CALL"]
        if run.decision_source is DecisionSource.VALIDATED_OUTPUT:
            kind = "VALIDATED_DECISION"
        elif run.decision_source is DecisionSource.SAFETY_GATE:
            kind = "SAFETY_GATE"
        elif termination in _UNUSABLE_ANSWER:
            kind = "INVALID_MODEL_OUTPUT"
        else:
            kind = "EXECUTION_FAILURE"
        failed = run.decision_source is DecisionSource.FAILURE
        action = run.result.recommended_action
        escalation = None
        if action is RecommendedAction.ESCALATE:
            escalation = kind if failed else "BUSINESS"
        usage = [a.usage for a in run.attempts]
        known = bool(usage) and all(usage)
        rows.append(
            {
                "case_id": run.case_id,
                "variant_id": run.variant_id,
                "run_id": run.run_id,
                "origin": run.execution_origin,
                "execution_status": termination,
                "outcome": kind,
                "escalation": escalation,
                "raw_proposed_action": _proposed_action(run.raw_output),
                "validated_action": None if failed else action,
                "final_action": action,
                "decided_by": run.decision_origin,
                "reason_codes": run.result.reason_codes,
                "issues": _issues_by_kind(run.issues),
                "model_calls": len(calls),
                "retries": sum(1 for s in calls if s.attempt > 1),
                "attempt_errors": [a.error for a in run.attempts if a.error],
                "tool_calls": [
                    {"tool": s.tool, "executed": s.executed, "error": s.error}
                    for s in trace
                    if s.kind == "TOOL_CALL"
                ],
                "input_tokens": sum(u.input_tokens for u in usage) if known else None,
                "output_tokens": sum(u.output_tokens for u in usage) if known else None,
                "duration_ms": run.duration_ms,
            }
        )
    return rows


# --- Execution ------------------------------------------------------------------------


class _StopRules:
    """Stop when more runs cannot tell anything new. Each one takes real time."""

    def __init__(self) -> None:
        self.failed_in_a_row = 0

    def __call__(self, run: RunRecord) -> str | None:
        if run.decision_source is DecisionSource.SAFETY_GATE:
            return None
        rejected = next(
            (a.error for a in run.attempts if (a.error or "").startswith(LLMRejected.__name__)),
            None,
        )
        if rejected is not None:
            return f"a call failed for a reason that will not go away: {rejected}"
        if run.raw_output is not None:
            self.failed_in_a_row = 0
            return None
        self.failed_in_a_row += 1
        return "two runs in a row ended without an answer" if self.failed_in_a_row > 1 else None


def _append(path: Path, entry: dict) -> None:
    with path.open("a", encoding="utf-8", newline="\n") as file:
        file.write(json.dumps(entry) + "\n")


def run_local(
    config: LocalConfig,
    out_dir: Path | None = None,
    transport: Transport | None = None,
    evidence: Path | None = None,
) -> Path:
    """Run every case through every variant with one local model, after preflight.

    ``evidence`` is a new file that receives every request and raw answer, one per line,
    followed after each run by a line naming that run.
    """
    failed = [check for check in preflight(config, transport) if not check.passed]
    if failed:
        raise DataError("preflight failed: " + "; ".join(f"{c.name}: {c.detail}" for c in failed))
    client = OllamaLLM(config.llm, transport)
    real = client.origin is ExecutionOrigin.REAL_LLM
    stop_after: Callable[[RunRecord], str | None] = _StopRules()
    if evidence is not None:
        try:
            evidence.open("x").close()
        except OSError as exc:
            raise DataError(f"{evidence.name}: cannot be written ({type(exc).__name__})") from exc
        client.observe(lambda send: _recorded(send, lambda entry: _append(evidence, entry)))
        rules = stop_after

        def stop_after(run: RunRecord) -> str | None:
            marker = {"run_id": run.run_id, "case_id": run.case_id, "variant_id": run.variant_id}
            _append(evidence, {"end_of_run": marker})
            return rules(run)

    saved = execute(
        [(packet, variant) for packet in _packets(config) for variant in config.variants],
        client,
        Budget(config.max_experiment_tokens, config.max_experiment_calls, "experiment budget"),
        config=config,
        dataset=config.dataset,
        note=REAL_NOTE if real else TRANSPORT_NOTE,
        out_dir=out_dir,
        environment={
            "code_sha256": _code_sha256(),
            "external_api_charge_usd": "0.00",
            "cost_note": _COST_NOTE,
        },
        stop_after=stop_after,
    )
    text = json.dumps(outcomes(saved), indent=2) + "\n"
    (saved / "outcomes.json").write_text(text, encoding="utf-8", newline="\n")
    return saved
