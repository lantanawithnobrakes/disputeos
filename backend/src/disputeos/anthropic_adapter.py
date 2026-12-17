"""Claude through the official Anthropic SDK. Never used unless ``real.py`` builds it.

One call here is one HTTP request: SDK retries, server-side model fallback, SDK tracing
and environment overrides are off. Reasoning blocks are handed back to the provider
unchanged and are neither read nor saved. Errors leave only a status code behind.
"""

import json
import re

import anthropic
import httpx2

from disputeos import llm
from disputeos.llm import (
    FinishReason,
    LLMError,
    LLMRejected,
    LLMRequest,
    LLMResponse,
    LLMTimeout,
    LLMUnavailable,
    ToolCall,
    ToolTurn,
)
from disputeos.pricing import Pricing
from disputeos.results import FAKE_MODEL_PREFIX, ExecutionOrigin, TokenUsage

BASE_URL = "https://api.anthropic.com"

_FINISHED = {
    "end_turn": FinishReason.COMPLETE,
    "tool_use": FinishReason.COMPLETE,
    "max_tokens": FinishReason.TRUNCATED,
    "model_context_window_exceeded": FinishReason.TRUNCATED,
    "refusal": FinishReason.REFUSED,
}
_SPEND_LIMITS = (
    anthropic.EnforcedSpendLimitReachedError,
    anthropic.ContractSpendLimitReachedError,
    anthropic.LinkedOrganizationSpendLimitReachedError,
)
_REFUSALS = {
    "cyber", "bio", "frontier_llm", "reasoning_extraction", "general_harms", "cryptanalysis",
}  # fmt: skip


class AnthropicLLM:
    """``transport`` replaces the network in tests. Such a client is always SIMULATED."""

    provider = "anthropic"
    runtime = None

    def __init__(
        self,
        api_key: str,
        model: str,
        effort: str,
        pricing: Pricing,
        transport: httpx2.BaseTransport | None = None,
    ) -> None:
        if transport is None and not llm.PAID_CALLS_ENABLED:
            raise LLMRejected(note="paid API calls are disabled: the approved budget is USD 0")
        self._model, self._effort = model, effort
        self.pricing = pricing
        self.model_id = model
        self.origin = ExecutionOrigin.REAL_LLM
        http_client = None
        if transport is not None:
            self.model_id = f"{FAKE_MODEL_PREFIX}transport-{model}"
            self.origin = ExecutionOrigin.SIMULATED
            http_client = httpx2.Client(transport=transport)
        self._client = anthropic.Anthropic(
            api_key=api_key,
            base_url=BASE_URL,
            max_retries=0,
            open_telemetry=False,
            http_client=http_client,
        )

    def complete(self, request: LLMRequest) -> LLMResponse:
        options = {}
        if request.tools:
            options["tools"] = [tool.model_dump(mode="json") for tool in request.tools]
        try:
            message = self._client.messages.create(
                model=self._model,
                max_tokens=request.max_output_tokens,
                system=request.system,
                messages=_messages(request),
                thinking={"type": "adaptive"},
                output_config={
                    "effort": self._effort,
                    "format": {
                        "type": "json_schema",
                        # Moves rules the provider cannot enforce into descriptions.
                        "schema": anthropic.transform_schema(request.output_schema),
                    },
                },
                # Other regions and tiers have other prices than the recorded ones.
                inference_geo="global",
                service_tier="standard_only",
                timeout=request.timeout_s,
                **options,
            )
        except anthropic.AnthropicError as exc:
            raise _normalized(exc) from None  # The original text may hold private details.
        return self._response(message)

    def _response(self, message: anthropic.types.Message) -> LLMResponse:
        seen = {
            "usage": _usage(message.usage),
            "model": message.model,
            "request_id": message._request_id,
        }
        # The same name, or the same name with a release date.
        if not re.fullmatch(re.escape(self._model) + r"(-\d{8})?", message.model):
            raise LLMRejected(note="another model answered", **seen)
        finish_reason = _FINISHED.get(message.stop_reason)
        if finish_reason is None:
            raise LLMRejected(note="unexpected stop reason", **seen)
        calls = tuple(
            ToolCall(call_id=block.id, name=block.name, arguments=json.dumps(block.input))
            for block in message.content
            if block.type == "tool_use"
        )
        if bool(calls) != (message.stop_reason == "tool_use") and finish_reason is (
            FinishReason.COMPLETE
        ):
            raise LLMRejected(note="stop reason and tool calls do not match", **seen)
        note = None
        if finish_reason is FinishReason.REFUSED:
            category = message.stop_details.category if message.stop_details else None
            note = f"refusal category: {category if category in _REFUSALS else 'not given'}"
        return LLMResponse(
            text="".join(block.text for block in message.content if block.type == "text"),
            finish_reason=finish_reason,
            tool_calls=calls,
            opaque=tuple(message.content),
            note=note,
            **seen,
        )


def _messages(request: LLMRequest) -> list[dict]:
    messages = [{"role": "user", "content": request.user}]
    for turn in request.turns:
        messages.append({"role": "assistant", "content": list(turn.opaque) or _rebuilt(turn)})
        # The provider wants every result of a turn in one message.
        results = [
            {
                "type": "tool_result",
                "tool_use_id": reply.call_id,
                "content": reply.content,
                "is_error": reply.is_error,
            }
            for reply in turn.replies
        ]
        messages.append({"role": "user", "content": results})
    return messages


def _rebuilt(turn: ToolTurn) -> list[dict]:
    """A turn that did not come from this provider, for example in a test."""
    text = [{"type": "text", "text": turn.text}] if turn.text else []
    return text + [
        {
            "type": "tool_use",
            "id": call.call_id,
            "name": call.name,
            "input": json.loads(call.arguments),
        }
        for call in turn.tool_calls
    ]


def _usage(usage: anthropic.types.Usage) -> TokenUsage | None:
    """The provider counts cached input separately; our total includes it."""
    read = usage.cache_read_input_tokens or 0
    written = usage.cache_creation_input_tokens or 0
    details = usage.output_tokens_details
    try:
        return TokenUsage(
            input_tokens=usage.input_tokens + read + written,
            output_tokens=usage.output_tokens,
            cache_read_tokens=read,
            cache_write_tokens=written,
            reasoning_tokens=None if details is None else details.thinking_tokens,
        )
    except (TypeError, ValueError):  # Not usable, so the call is charged at its worst case.
        return None


def _normalized(exc: anthropic.AnthropicError) -> LLMError:
    if isinstance(exc, anthropic.APITimeoutError):
        return LLMTimeout()
    if isinstance(exc, anthropic.APIConnectionError):
        return LLMUnavailable(note="no connection")
    if not isinstance(exc, anthropic.APIStatusError):
        return LLMRejected(note="the SDK refused the call")
    seen = {"note": f"HTTP {exc.status_code}", "request_id": exc.request_id}
    if isinstance(exc, _SPEND_LIMITS):
        return LLMRejected(**{**seen, "note": f"{seen['note']}, spending limit reached"})
    if exc.status_code in (408, 504):
        return LLMTimeout(**seen)
    if exc.status_code in (409, 429) or exc.status_code >= 500:
        return LLMUnavailable(**seen)
    return LLMRejected(**seen)
