"""Local models through Ollama's HTTP API, on this computer only.

No data leaves the machine and no external service charges for it. The endpoint must be a
loopback address, and a model that the local server would forward elsewhere is refused.
Two rules follow from how Ollama behaves (see ``docs/LOCAL_INFERENCE.md``):

- A schema and tools are never sent together, because the schema then keeps the model
  from calling tools. With tools offered, the final answer is generated once more without
  them and under the schema.
- ``truncate`` is off. By default Ollama drops old messages of a long conversation
  without saying so, and the model would judge a case it has not seen whole.
"""

import http.client
import json
import socket
import time
from collections.abc import Callable
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import Field, StringConstraints, field_validator

from disputeos.llm import (
    FinishReason,
    LLMError,
    LLMRejected,
    LLMRequest,
    LLMResponse,
    LLMTimeout,
    LLMUnavailable,
    ToolCall,
)
from disputeos.results import (
    FAKE_MODEL_PREFIX,
    ExecutionOrigin,
    LocalRuntime,
    ServerTiming,
    TokenUsage,
)
from disputeos.schemas import Model, Text

LOOPBACK_HOSTS = ("127.0.0.1", "::1")  # Addresses, not names that could point elsewhere.
SCHEMA_PREAMBLE = "Your final answer must be one JSON object that follows this JSON schema:"
_DONE = {"stop": FinishReason.COMPLETE, "length": FinishReason.TRUNCATED}

# (method, path, body, time limit) -> (HTTP status, decoded JSON body)
Transport = Callable[[str, str, dict | None, float], tuple[int, dict]]


def is_cloud_name(model: str) -> bool:
    tag = model.rpartition(":")[2].lower()
    return tag == "cloud" or tag.endswith("-cloud")


class LocalModel(Model):
    """Everything about the local model that can change an answer."""

    provider: Literal["ollama"]
    endpoint: Text
    server_version: Text
    model: Text
    digest: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
    quantization: Text
    num_ctx: Annotated[int, Field(ge=2048, le=262144)]
    think: bool
    temperature: Annotated[float, Field(ge=0, le=2)]
    seed: int
    presence_penalty: Annotated[float, Field(ge=0, le=2)]
    keep_alive: Text

    @field_validator("endpoint")
    @classmethod
    def _is_loopback(cls, value: str) -> str:
        url = urlsplit(value)
        plain = url.path in ("", "/") and not (url.query or url.fragment or url.username)
        if url.scheme != "http" or url.hostname not in LOOPBACK_HOSTS or not url.port or not plain:
            raise ValueError("the endpoint must be http://127.0.0.1:<port> or http://[::1]:<port>")
        return value

    @field_validator("model")
    @classmethod
    def _runs_here(cls, value: str) -> str:
        if is_cloud_name(value):
            raise ValueError("cloud models are not allowed")
        return value


def loopback(endpoint: str) -> Transport:
    """Plain HTTP to this computer. Proxy variables and redirects are not followed."""
    url = urlsplit(endpoint)

    def send(method: str, path: str, body: dict | None, timeout: float) -> tuple[int, dict]:
        connection = http.client.HTTPConnection(url.hostname, url.port, timeout=timeout)
        try:
            payload = None if body is None else json.dumps(body).encode("utf-8")
            connection.request(method, path, payload, {"Content-Type": "application/json"})
            response = connection.getresponse()
            data = response.read()
            status = response.status
        finally:
            connection.close()
        try:
            decoded = json.loads(data)
        except ValueError:
            decoded = {}
        return status, decoded if isinstance(decoded, dict) else {}

    return send


def call(send: Transport, method: str, path: str, body: dict | None, timeout: float) -> dict:
    """One request, with failures turned into our error classes. No server text is kept."""
    try:
        status, data = send(method, path, body, timeout)
    except (TimeoutError, socket.timeout):
        raise LLMTimeout from None
    except (OSError, http.client.HTTPException):
        raise LLMUnavailable(note="no connection") from None
    if status == 200:
        return data
    note = f"HTTP {status}"
    if "context" in str(data.get("error", "")).lower():
        # Neither temporary nor a broken setup: this conversation is too long.
        raise LLMError(note="the conversation does not fit the context window")
    if status in (408, 504):
        raise LLMTimeout(note=note)
    if status in (429, 500, 502, 503):
        raise LLMUnavailable(note=note)
    raise LLMRejected(note=note)


def _schema_text(system: str, schema: dict) -> str:
    return f"{system}\n\n{SCHEMA_PREAMBLE}\n{json.dumps(schema)}"


def messages(request: LLMRequest) -> list[dict]:
    """The conversation in Ollama's form. Tool results keep the order of their calls."""
    result = [
        {"role": "system", "content": _schema_text(request.system, request.output_schema)},
        {"role": "user", "content": request.user},
    ]
    for turn in request.turns:
        names = {c.call_id: c.name for c in turn.tool_calls}
        assistant = {
            "role": "assistant",
            "content": turn.text,
            "tool_calls": [
                {
                    "id": c.call_id,
                    "function": {"name": c.name, "arguments": json.loads(c.arguments)},
                }
                for c in turn.tool_calls
            ],
        }
        if turn.opaque:
            assistant["thinking"] = "".join(turn.opaque)
        result.append(assistant)
        result += [
            {
                "role": "tool",
                "tool_name": names[reply.call_id],
                "tool_call_id": reply.call_id,
                "content": reply.content,
            }
            for reply in turn.replies
        ]
    return result


def _count(value: object) -> int | None:
    return value if isinstance(value, int) and value >= 0 else None


def _usage(data: dict) -> TokenUsage | None:
    sent, made = _count(data.get("prompt_eval_count")), _count(data.get("eval_count"))
    cached = _count(data.get("prompt_eval_cached_count")) or 0
    # More cached than sent would mean the counts are not what we take them for.
    if sent is None or made is None or cached > sent:
        return None
    return TokenUsage(input_tokens=sent, output_tokens=made, cache_read_tokens=cached)


def _add(first: TokenUsage | None, second: TokenUsage | None) -> TokenUsage | None:
    if first is None or second is None:
        return None
    names = ("input_tokens", "output_tokens", "cache_read_tokens")
    return TokenUsage(**{n: getattr(first, n) + getattr(second, n) for n in names})


def _timing(replies: list[dict]) -> ServerTiming:
    """What the server measured, in milliseconds. It reports nanoseconds."""

    def total(name: str) -> int | None:
        values = [_count(reply.get(name)) for reply in replies]
        return None if None in values else round(sum(values) / 1_000_000)

    return ServerTiming(
        requests=len(replies),
        load_ms=total("load_duration"),
        prompt_ms=total("prompt_eval_duration"),
        generation_ms=total("eval_duration"),
    )


class OllamaLLM:
    """``transport`` replaces the server in tests. Such a client is always SIMULATED."""

    pricing = None  # No external charge. Hardware and electricity are not estimated.
    provider = "ollama"

    def __init__(self, settings: LocalModel, transport: Transport | None = None) -> None:
        self._settings = settings
        self.model_id = settings.model
        self.origin = ExecutionOrigin.REAL_LLM
        if transport is not None:
            self.model_id = f"{FAKE_MODEL_PREFIX}transport-{settings.model}"
            self.origin = ExecutionOrigin.SIMULATED
        self._send = transport or loopback(settings.endpoint)
        self.runtime = LocalRuntime(
            server_version=settings.server_version,
            model_digest=settings.digest,
            quantization=settings.quantization,
            context_tokens=settings.num_ctx,
            thinking=settings.think,
        )

    def observe(self, wrap: Callable[[Transport], Transport]) -> None:
        """Put a recorder around the transport. The server and the origin stay as they are."""
        self._send = wrap(self._send)

    def body(self, request: LLMRequest, *, tools: bool) -> dict:
        """One chat request: with tools, or under the schema, never both."""
        s = self._settings
        body = {
            "model": s.model,
            "messages": messages(request),
            "stream": False,
            "think": s.think,
            "truncate": False,
            "shift": False,
            "keep_alive": s.keep_alive,
            "options": {
                "num_ctx": s.num_ctx,
                "num_predict": request.max_output_tokens,
                "temperature": s.temperature,
                "seed": s.seed,
                "presence_penalty": s.presence_penalty,
            },
        }
        if tools:
            body["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": t.name,
                        "description": t.description,
                        "parameters": t.input_schema,
                    },
                }
                for t in request.tools
            ]
        else:
            body["format"] = request.output_schema
        return body

    def complete(self, request: LLMRequest) -> LLMResponse:
        deadline = time.monotonic() + request.timeout_s
        first = self._chat(self.body(request, tools=bool(request.tools)), request.timeout_s)
        response = self._response(first, request, [first])
        if not request.tools or response.tool_calls:
            return response
        if response.finish_reason is not FinishReason.COMPLETE:
            return response
        # The model is done with tools. Ask for the answer again, under the schema.
        left = deadline - time.monotonic()
        if left <= 0:
            raise LLMTimeout(note="no time left for the final answer", usage=response.usage)
        try:
            second = self._chat(self.body(request, tools=False), left)
        except LLMError as exc:
            exc.usage = None  # The second request's tokens are unknown.
            raise
        final = self._response(second, request, [first, second])
        if final.tool_calls:
            raise LLMRejected(note="tool call although no tools were offered", usage=final.usage)
        return final.model_copy(update={"usage": _add(response.usage, _usage(second))})

    def _chat(self, body: dict, timeout: float) -> dict:
        return call(self._send, "POST", "/api/chat", body, timeout)

    def _response(self, data: dict, request: LLMRequest, replies: list[dict]) -> LLMResponse:
        seen = {"usage": _usage(data), "model": str(data.get("model") or "unknown")}
        if data.get("remote_model") or data.get("remote_host"):
            raise LLMRejected(note="answered by a remote model", **seen)
        if data.get("model") != self._settings.model:
            raise LLMRejected(note="another model answered", **seen)
        finish = _DONE.get(data.get("done_reason")) if data.get("done") is True else None
        message = data.get("message")
        if finish is None or not isinstance(message, dict):
            raise LLMRejected(note="unexpected stop reason", **seen)
        calls = []
        for number, item in enumerate(message.get("tool_calls") or (), start=1):
            function = item.get("function") if isinstance(item, dict) else None
            if not isinstance(function, dict) or not isinstance(function.get("name"), str):
                raise LLMRejected(note="malformed tool call", **seen)
            calls.append(
                ToolCall(
                    call_id=item.get("id") or f"call-{len(request.turns) + 1}-{number}",
                    name=function["name"],
                    arguments=json.dumps(function.get("arguments", {})),
                )
            )
        thinking = message.get("thinking")
        return LLMResponse(
            text=message.get("content") or "",
            finish_reason=finish,
            tool_calls=tuple(calls),
            opaque=(thinking,) if thinking else (),
            timing=_timing(replies),
            **seen,
        )
