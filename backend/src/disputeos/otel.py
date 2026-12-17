"""Export saved traces as OpenTelemetry spans with OpenInference names, for Arize Phoenix.

The result follows the OTLP JSON encoding. Writing it to a file needs nothing beyond
this package. Sending it needs the optional ``phoenix`` extra and reaches only this
computer. Only facts of the trace and the structured result are exported: no prompt, no
raw model text, no tool result and no reasoning.
"""

import base64
import json
import urllib.error
import urllib.request
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

from disputeos import __version__
from disputeos.experiment import load_runs
from disputeos.loader import DataError
from disputeos.results import RunRecord
from disputeos.trace import (
    AssessmentSpan,
    DecisionSpan,
    ModelCallSpan,
    RunSpan,
    Span,
    SpanStatus,
    ToolCallSpan,
    load_traces,
)

PHOENIX_ENDPOINT = "http://127.0.0.1:6006/v1/traces"
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_INTERNAL = 1  # SPAN_KIND_INTERNAL
_STATUS = {SpanStatus.OK: 1, SpanStatus.ERROR: 2}  # STATUS_CODE_OK, STATUS_CODE_ERROR


def _value(value: object) -> dict:
    """One OTLP attribute value. 64-bit integers are text in this encoding."""
    if isinstance(value, bool):
        return {"boolValue": value}
    if isinstance(value, int):
        return {"intValue": str(value)}
    if isinstance(value, float):
        return {"doubleValue": value}
    return {"stringValue": str(value)}


def _attributes(values: dict) -> list[dict]:
    return [{"key": k, "value": _value(v)} for k, v in values.items() if v is not None]


def _json(value: object) -> str:
    return json.dumps(value, sort_keys=True)


def _run(span: RunSpan, run: RunRecord) -> tuple[str, dict]:
    result = run.result
    output = {
        "recommended_action": result.recommended_action,
        "reason_codes": result.reason_codes,
        "validation_status": result.validation_status,
        "human_review_required": result.human_review_required,
    }
    return f"variant {span.variant_id}: {span.case_id}", {
        "openinference.span.kind": "AGENT",
        "agent.name": f"disputeos-variant-{span.variant_id.lower()}",
        "session.id": run.experiment_id,
        "input.value": span.case_id,
        "input.mime_type": "text/plain",
        "output.value": _json(output),
        "output.mime_type": "application/json",
        "disputeos.run_id": span.run_id,
        "disputeos.execution_origin": span.execution_origin,
        "disputeos.decision_source": span.decision_source,
        "disputeos.decision_origin": span.decision_origin,
        "disputeos.termination": span.termination,
        "disputeos.packet_sha256": run.packet_sha256,
        "disputeos.prompt_sha256": run.prompt_sha256,
        "disputeos.config_sha256": run.config_sha256,
        "disputeos.provider": run.provider,
        **_local(run),
    }


def _local(run: RunRecord) -> dict:
    if run.local_runtime is None:
        return {}
    return {f"disputeos.local.{k}": v for k, v in run.local_runtime.model_dump().items()}


def _model_call(span: ModelCallSpan, run: RunRecord) -> tuple[str, dict]:
    provider = None if run.provider == "fake" else run.provider
    facts = {
        "openinference.span.kind": "LLM",
        "llm.model_name": span.reported_model or run.model_id,
        "llm.system": provider,
        "llm.provider": provider,
        "disputeos.turn": span.turn,
        "disputeos.attempt": span.attempt,
        "disputeos.outcome": span.outcome,
        "disputeos.error": span.error,
    }
    if span.usage is not None:  # Absent means unknown, so nothing is exported as zero.
        usage = span.usage
        facts |= {
            "llm.token_count.prompt": usage.input_tokens,
            "llm.token_count.completion": usage.output_tokens,
            "llm.token_count.total": usage.input_tokens + usage.output_tokens,
            "llm.token_count.prompt_details.cache_read": usage.cache_read_tokens,
            "llm.token_count.prompt_details.cache_write": usage.cache_write_tokens,
            "llm.token_count.completion_details.reasoning": usage.reasoning_tokens,
        }
    if span.cost is not None:
        facts |= {
            "llm.cost.total": span.cost.charged_microusd / 1_000_000,
            "disputeos.cost_basis": span.cost.basis,
        }
    return f"model call, turn {span.turn}", facts


def _tool_call(span: ToolCallSpan) -> tuple[str, dict]:
    return span.tool or "tool", {
        "openinference.span.kind": "TOOL",
        "tool.name": span.tool,
        "tool.id": span.call_id,
        "input.value": span.arguments,
        "input.mime_type": "text/plain",  # Cleaned and shortened, so not always JSON.
        "output.value": _json({"returned_ids": span.returned_ids, "error": span.error}),
        "output.mime_type": "application/json",
        "disputeos.executed": span.executed,
        "disputeos.result_sha256": span.result_sha256,
    }


def _assessment(span: AssessmentSpan) -> tuple[str, dict]:
    content = span.model_dump(mode="json", include={"changes", "triggers"})
    return f"assessment by {span.origin}", {
        "openinference.span.kind": "CHAIN",
        "output.value": _json(content),
        "output.mime_type": "application/json",
        "disputeos.assessment_origin": span.origin,
    }


def _decision(span: DecisionSpan) -> tuple[str, dict]:
    inputs = span.model_dump(
        mode="json", include={"ledger", "triggers", "unresolved", "model_action"}
    )
    return "policy decision", {
        "openinference.span.kind": "CHAIN",
        "input.value": _json(inputs),
        "input.mime_type": "application/json",
        "output.value": span.action,
        "output.mime_type": "text/plain",
        "disputeos.decision_origin": span.origin,
    }


def _convert(span: Span, start_ns: int, run: RunRecord) -> dict:
    if isinstance(span, RunSpan):
        name, facts = _run(span, run)
    elif isinstance(span, ModelCallSpan):
        name, facts = _model_call(span, run)
    elif isinstance(span, ToolCallSpan):
        name, facts = _tool_call(span)
    elif isinstance(span, AssessmentSpan):
        name, facts = _assessment(span)
    elif isinstance(span, DecisionSpan):
        name, facts = _decision(span)
    else:
        name, facts = "validation", {
            "openinference.span.kind": "GUARDRAIL",
            "output.value": _json(span.issues),
            "output.mime_type": "application/json",
        }
    # One microsecond per step keeps the recorded order when steps start in the same
    # millisecond. A viewer sorts by time and knows no sequence numbers.
    begin = start_ns + span.start_offset_ms * 1_000_000 + span.sequence * 1_000
    converted = {
        "traceId": span.trace_id,
        "spanId": span.span_id,
        "name": name,
        "kind": _INTERNAL,
        "startTimeUnixNano": str(begin),
        "endTimeUnixNano": str(begin + span.duration_ms * 1_000_000),
        "attributes": _attributes(facts),
        "status": {"code": _STATUS[span.status]},
    }
    if span.parent_span_id is not None:
        converted["parentSpanId"] = span.parent_span_id
    return converted


def to_otlp(traces: Iterable[tuple[Span, ...]], runs: Iterable[RunRecord]) -> dict:
    """Simulated and real runs go to separate projects, so a viewer cannot mix them up."""
    by_id = {run.run_id: run for run in runs}
    groups: dict[str, list[dict]] = {}
    for trace in traces:
        run = by_id.get(trace[0].run_id)
        if run is None:
            raise DataError(f"no run record for trace {trace[0].run_id}")
        start_ns = (trace[0].started_at - _EPOCH) // timedelta(microseconds=1) * 1000
        spans = [_convert(span, start_ns, run) for span in trace]
        groups.setdefault(run.execution_origin, []).extend(spans)
    return {
        "resourceSpans": [
            {
                "resource": {
                    "attributes": _attributes(
                        {
                            "service.name": "disputeos",
                            "openinference.project.name": f"disputeos-{origin.lower()}",
                            "disputeos.execution_origin": origin,
                        }
                    )
                },
                "scopeSpans": [
                    {"scope": {"name": "disputeos", "version": __version__}, "spans": spans}
                ],
            }
            for origin, spans in groups.items()
        ]
    }


def export_directory(run_dir: Path) -> dict:
    """Convert one saved experiment."""
    runs = load_runs(run_dir / "runs.jsonl")
    return to_otlp(load_traces(run_dir / "traces.jsonl").values(), runs)


def _with_binary_ids(payload: dict) -> dict:
    """OTLP JSON writes IDs in hex, but the Protobuf JSON reader expects base64."""
    copy = json.loads(json.dumps(payload))
    for resource in copy["resourceSpans"]:
        for scope in resource["scopeSpans"]:
            for span in scope["spans"]:
                for name in ("traceId", "spanId", "parentSpanId"):
                    if name in span:
                        span[name] = base64.b64encode(bytes.fromhex(span[name])).decode("ascii")
    return copy


def encode(payload: dict) -> bytes:
    """The binary form, which is the one that Phoenix documents."""
    try:
        from google.protobuf.json_format import ParseDict
        from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import (
            ExportTraceServiceRequest,
        )
    except ImportError:
        raise DataError("sending traces needs: pip install 'disputeos[phoenix]'") from None
    return ParseDict(_with_binary_ids(payload), ExportTraceServiceRequest()).SerializeToString()


def send(payload: dict, endpoint: str = PHOENIX_ENDPOINT) -> None:
    """Hand the spans to a collector on this computer."""
    url = urlsplit(endpoint)
    if url.scheme != "http" or url.hostname not in ("127.0.0.1", "localhost", "::1"):
        raise DataError("traces are only sent to a collector on this computer")
    request = urllib.request.Request(
        endpoint, encode(payload), {"Content-Type": "application/x-protobuf"}, method="POST"
    )
    # No proxy: the request must not leave this computer.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=10):
            pass
    except urllib.error.URLError as exc:
        raise DataError(f"no collector accepted the traces at {endpoint}") from exc
