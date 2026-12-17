"""The real adapter, driven through the official SDK with canned HTTP responses.

Nothing leaves the process: an in-memory transport answers, and ``conftest`` blocks the
network besides. Every run made this way is marked SIMULATED.
"""

import json
from datetime import date

import pytest

anthropic = pytest.importorskip("anthropic", reason="needs the optional SDK")
import httpx2  # noqa: E402

from conftest import TENANT  # noqa: E402
from disputeos.anthropic_adapter import AnthropicLLM  # noqa: E402
from disputeos.llm import (  # noqa: E402
    FinishReason,
    LLMRejected,
    LLMRequest,
    LLMTimeout,
    LLMUnavailable,
)
from disputeos.loader import load_packet  # noqa: E402
from disputeos.pricing import Pricing  # noqa: E402
from disputeos.real import load_real_config  # noqa: E402
from disputeos.results import ExecutionOrigin, ModelAnalysis, TokenUsage  # noqa: E402
from disputeos.tools import TOOLS, tool_specs  # noqa: E402
from disputeos.variant_b import run_variant_b  # noqa: E402
from disputeos.variant_c import run_variant_c  # noqa: E402

KEY = "sk-ant-api03-not-a-real-key"
MODEL = "claude-sonnet-5"
USAGE = {"input_tokens": 1000, "output_tokens": 200}
PRICES = Pricing(
    input_usd_per_mtok="2.00",
    cache_write_usd_per_mtok="4.00",
    cache_read_usd_per_mtok="0.20",
    output_usd_per_mtok="10.00",
    source="test",
    checked_on=date(2026, 12, 16),
    overhead_tokens_per_call=0,
)


def message(*content, stop="end_turn", usage=USAGE, model=MODEL, **more):
    body = {
        "id": "msg_1", "type": "message", "role": "assistant", "model": model,
        "content": list(content), "stop_reason": stop, "stop_sequence": None, "usage": usage,
    }  # fmt: skip
    return httpx2.Response(200, json={**body, **more}, headers={"request-id": "req_test"})


def error(status, kind="api_error", text="PRIVATE provider text", details=None):
    body = {"type": kind, "message": text}
    if details is not None:
        body["details"] = details
    headers = {"request-id": "req_failed"}
    return httpx2.Response(status, json={"type": "error", "error": body}, headers=headers)


def text(value):
    return {"type": "text", "text": value if isinstance(value, str) else json.dumps(value)}


def use(call_id, name, **arguments):
    return {"type": "tool_use", "id": call_id, "name": name, "input": arguments}


def adapter(*steps):
    """An adapter with scripted HTTP responses, and the list of requests it sent."""
    sent, steps = [], list(steps)

    def answer(request):
        sent.append(request)
        step = steps.pop(0)
        if isinstance(step, Exception):
            raise step
        return step

    client = AnthropicLLM(KEY, MODEL, "high", PRICES, transport=httpx2.MockTransport(answer))
    return client, sent


def body(request):
    return json.loads(request.content)


def ask(**changes):
    values = {
        "system": "Task.",
        "user": "Case.",
        "output_schema": ModelAnalysis.model_json_schema(),
        "max_output_tokens": 500,
        "timeout_s": 7.0,
    }
    return LLMRequest(**{**values, **changes})


# --- What is sent -----------------------------------------------------------------------


def test_adapter_cannot_reach_the_network_while_paid_calls_are_off():
    with pytest.raises(LLMRejected) as caught:
        AnthropicLLM(KEY, MODEL, "high", PRICES)
    assert "disabled" in caught.value.note


def test_request_is_explicit_and_ignores_the_environment(monkeypatch):
    for name, value in {
        "ANTHROPIC_API_KEY": "sk-ant-api03-other",
        "ANTHROPIC_AUTH_TOKEN": "sk-ant-oat01-subscription",
        "ANTHROPIC_BASE_URL": "http://example.invalid",
    }.items():
        monkeypatch.setenv(name, value)
    client, sent = adapter(message(text("{}")))
    client.complete(ask())
    (request,) = sent
    assert str(request.url) == "https://api.anthropic.com/v1/messages"
    assert request.headers["authorization"] == f"Bearer {KEY}"
    assert "x-api-key" not in request.headers  # This SDK version sends keys as a bearer.
    assert set(request.extensions["timeout"].values()) == {7.0}
    sent_body = body(request)
    assert sent_body["model"] == MODEL and sent_body["max_tokens"] == 500
    assert sent_body["thinking"] == {"type": "adaptive"}
    assert sent_body["output_config"]["effort"] == "high"
    assert (sent_body["inference_geo"], sent_body["service_tier"]) == ("global", "standard_only")
    assert not {"fallbacks", "tools", "temperature", "stream"} & set(sent_body)


def test_output_schema_holds_only_what_the_provider_can_enforce():
    """Local validation keeps the rules that are dropped here."""
    client, sent = adapter(message(text("{}")))
    client.complete(ask())
    wanted = body(sent[0])["output_config"]["format"]
    assert wanted["type"] == "json_schema"
    assert set(wanted["schema"]["required"]) == set(ModelAnalysis.model_fields)

    def check(node):
        if isinstance(node, list):
            for item in node:
                check(item)
        elif isinstance(node, dict):
            assert not {"minLength", "maxLength", "pattern", "oneOf"} & set(node)
            assert node.get("minItems", 0) in (0, 1)
            if node.get("type") == "object":
                assert node["additionalProperties"] is False
            for name, item in node.items():
                if name in ("properties", "$defs"):
                    check(list(item.values()))
                elif name in ("items", "anyOf"):
                    check(item)

    check(wanted["schema"])


# --- What comes back --------------------------------------------------------------------


def test_answer_usage_and_version_are_translated():
    usage = {
        "input_tokens": 10, "cache_read_input_tokens": 600, "cache_creation_input_tokens": 90,
        "output_tokens": 50, "output_tokens_details": {"thinking_tokens": 30},
    }  # fmt: skip
    hidden = {"type": "thinking", "thinking": "", "signature": "opaque"}
    client, _ = adapter(message(hidden, text("part 1, "), text("part 2"), usage=usage))
    response = client.complete(ask())
    assert (response.text, response.finish_reason) == ("part 1, part 2", FinishReason.COMPLETE)
    assert (response.model, response.request_id) == (MODEL, "req_test")
    assert response.usage == TokenUsage(
        input_tokens=700, output_tokens=50, cache_read_tokens=600, cache_write_tokens=90,
        reasoning_tokens=30,
    )  # fmt: skip
    assert "opaque" not in response.model_dump_json()
    cost = PRICES.charge(99_999, response.usage)
    assert cost.charged_microusd == 10 * 2 + 600 // 5 + 90 * 4 + 50 * 10


@pytest.mark.parametrize(
    ("response", "reason", "note"),
    [
        (message(text("{"), stop="max_tokens"), FinishReason.TRUNCATED, None),
        (
            message(text("{"), stop="model_context_window_exceeded"),
            FinishReason.TRUNCATED,
            None,
        ),
        (
            message(stop="refusal", stop_details={"type": "refusal", "category": "cyber"}),
            FinishReason.REFUSED,
            "refusal category: cyber",
        ),
        (message(stop="refusal"), FinishReason.REFUSED, "refusal category: not given"),
    ],
)
def test_unfinished_answers_are_not_complete(response, reason, note):
    client, _ = adapter(response)
    got = client.complete(ask())
    assert (got.finish_reason, got.note) == (reason, note)


@pytest.mark.parametrize(
    ("response", "note"),
    [
        (message(text("{}"), model="claude-haiku-5-5"), "another model answered"),
        (message(text("{}"), model="claude-sonnet-5-5"), "another model answered"),
        (message(text("{}"), stop="pause_turn"), "unexpected stop reason"),
        (message(text("{}"), stop="tool_use"), "stop reason and tool calls do not match"),
        (message(use("t1", "get_case")), "stop reason and tool calls do not match"),
    ],
)
def test_unexpected_answers_are_rejected_but_their_usage_counts(response, note):
    client, _ = adapter(response)
    with pytest.raises(LLMRejected) as caught:
        client.complete(ask())
    assert caught.value.note == note and caught.value.usage.input_tokens == 1000


def test_impossible_usage_counts_as_unknown():
    client, _ = adapter(
        message(
            text("{}"),
            usage={**USAGE, "output_tokens_details": {"thinking_tokens": 201}},
        )
    )
    assert client.complete(ask()).usage is None


_SPENT = {"error_code": "enforced_spend_limit_reached"}


@pytest.mark.parametrize(
    ("step", "expected", "note"),
    [
        (httpx2.ReadTimeout("PRIVATE"), LLMTimeout, None),
        (error(504, "timeout_error"), LLMTimeout, "HTTP 504"),
        (httpx2.ConnectError("PRIVATE"), LLMUnavailable, "no connection"),
        (error(429, "rate_limit_error"), LLMUnavailable, "HTTP 429"),
        (error(500), LLMUnavailable, "HTTP 500"),
        (error(529, "overloaded_error"), LLMUnavailable, "HTTP 529"),
        (error(400, "invalid_request_error"), LLMRejected, "HTTP 400"),
        (error(401, "authentication_error"), LLMRejected, "HTTP 401"),
        (error(402, "billing_error"), LLMRejected, "HTTP 402"),
        (error(404, "not_found_error"), LLMRejected, "HTTP 404"),
        (
            error(429, "rate_limit_error", details=_SPENT),
            LLMRejected,
            "HTTP 429, spending limit reached",
        ),
    ],
)
def test_errors_are_normalized_without_sdk_retries_or_provider_text(step, expected, note):
    client, sent = adapter(step)
    with pytest.raises(expected) as caught:
        client.complete(ask())
    assert len(sent) == 1
    assert type(caught.value) is expected and caught.value.note == note
    assert "PRIVATE" not in str(caught.value) and caught.value.__suppress_context__
    if note and note.startswith("HTTP"):
        assert caught.value.request_id == "req_failed"


# --- Tool calls over several turns ------------------------------------------------------


def variant(letter):
    return next(v for v in load_real_config().variants if v.variant_id == letter)


def run(runner, letter, client, case_id="DUP-001"):
    return runner(
        load_packet(TENANT, case_id), client, variant(letter),
        experiment_id="EXP-TEST", dataset="pilot", sleep=lambda seconds: None,
    )  # fmt: skip


ANSWER = {
    "case_id": "DUP-001",
    "recommended_action": "ESCALATE",
    "reason_codes": ["PARTIAL_REFUND"],
    "claims": [{
        "statement": "The customer disputes a charge.",
        "evidence_refs": [{"source_id": "DUP-001", "field": "claim_text"}],
        "policy_refs": [],
    }],
    "contradictions": [],
    "missing_evidence": [],
    "next_actions": ["Review the refund."],
    "draft_response": None,
}  # fmt: skip
THOUGHTS = (
    {"type": "thinking", "thinking": "", "signature": "c2VjcmV0"},
    {"type": "redacted_thinking", "data": "aGlkZGVu"},
)


def test_parallel_calls_and_reasoning_blocks_go_back_unchanged():
    first = (*THOUGHTS, use("t1", "get_case"), use("t2", "get_policy"), use("t3", "nonsense"))
    client, sent = adapter(message(*first, stop="tool_use"), message(text(ANSWER)))
    record, trace = run(run_variant_b, "B", client)
    assert record.result.reason_codes == ("PARTIAL_REFUND",) and record.issues == ()
    opening, assistant, results = body(sent[1])["messages"]
    assert opening == body(sent[0])["messages"][0]
    assert assistant["role"] == "assistant"
    assert assistant["content"][:2] == list(THOUGHTS)
    calls = assistant["content"][2:]
    assert [(c["id"], c["name"], c["input"]) for c in calls] == [
        ("t1", "get_case", {}), ("t2", "get_policy", {}), ("t3", "nonsense", {}),
    ]  # fmt: skip
    assert results["role"] == "user"
    assert [(r["type"], r["tool_use_id"], r["is_error"]) for r in results["content"]] == [
        ("tool_result", "t1", False), ("tool_result", "t2", False), ("tool_result", "t3", True),
    ]  # fmt: skip
    assert body(sent[0])["tools"] == body(sent[1])["tools"]
    assert {t["name"] for t in body(sent[0])["tools"]} == {t.name for t in tool_specs(TOOLS)}
    saved = record.model_dump_json() + "".join(span.model_dump_json() for span in trace)
    for secret in (KEY, "c2VjcmV0", "aGlkZGVu"):
        assert secret not in saved


def test_hidden_reasoning_is_reserved_as_input_of_the_next_call():
    usage = {"input_tokens": 1000, "output_tokens": 12_345}
    client, _ = adapter(
        message(*THOUGHTS, use("t1", "get_case"), stop="tool_use", usage=usage),
        message(use("t2", "get_policy"), stop="tool_use", usage=USAGE),
        message(text(ANSWER)),
    )
    record, trace = run(run_variant_b, "B", client)
    reserved = [a.cost.reserved_microusd for a in record.attempts]
    assert reserved[1] - reserved[0] > 12_345 * 4  # At the dearest input price.


def test_variant_c_records_an_assessment_and_decides_by_policy():
    calls = (
        use("t1", "get_case"),
        use("t2", "get_policy"),
        use(
            "t3", "record_assessment", requirement_id="DUP-R1", status="MISSING",
            evidence_refs=[], explanation="Nothing.",
        ),
    )  # fmt: skip
    client, _ = adapter(message(*calls, stop="tool_use"), message(text(ANSWER)))
    record, trace = run(run_variant_c, "C", client)
    assert record.variant_id == "C" and record.ledger is not None
    assert "PARTIAL_REFUND" in record.result.reason_codes
    assert record.execution_origin is ExecutionOrigin.SIMULATED
    assert record.model_id == f"fake-transport-{MODEL}"
    assert {a.reported_model for a in record.attempts} == {MODEL}
    assert "DECISION" in {span.kind for span in trace}


def test_invalid_structured_output_fails_closed():
    client, sent = adapter(message(text({**ANSWER, "surprise": 1})), message(text(ANSWER)))
    record, _ = run(run_variant_b, "B", client)
    assert record.result.reason_codes == ("INVALID_MODEL_OUTPUT",) and len(sent) == 1


def test_a_retry_is_ours_is_recorded_and_is_charged():
    client, sent = adapter(error(529), message(text(ANSWER)))
    record, _ = run(run_variant_b, "B", client)
    first, second = record.attempts
    assert len(sent) == 2 and body(sent[0]) == body(sent[1])
    assert first.error == "LLMUnavailable: HTTP 529" and first.request_id == "req_failed"
    assert first.cost.basis == "RESERVATION"
    assert first.cost.charged_microusd == first.cost.reserved_microusd > 0
    assert second.cost.charged_microusd == 1000 * 2 + 200 * 10
    assert "PRIVATE" not in record.model_dump_json()
