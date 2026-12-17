"""Provider-independent model interface and an offline fake adapter.

The fake adapter is the default everywhere. ``ollama_adapter.py`` runs a model on this
computer and is reached through ``local.py``. ``anthropic_adapter.py`` calls a paid
service and is switched off.
"""

import json
from collections.abc import Iterable
from enum import StrEnum
from typing import Any, Protocol

from pydantic import Field

from disputeos.pricing import Pricing
from disputeos.results import (
    FAKE_MODEL_PREFIX,
    Count,
    ExecutionOrigin,
    LocalRuntime,
    ServerTiming,
    TokenUsage,
)
from disputeos.schemas import Model, Text


# Owner decision of 2026-12-16: the budget for paid APIs is USD 0. While this is False,
# the adapter for a paid provider cannot reach the network. Changing it needs the owner.
PAID_CALLS_ENABLED = False


class LLMError(Exception):
    """The call failed. Messages are never saved: run records keep only the class name.

    An adapter may add facts that are safe to save: a note in its own words and what the
    provider reported before the answer was rejected.
    """

    def __init__(
        self,
        *args: object,
        note: str | None = None,
        usage: TokenUsage | None = None,
        model: str | None = None,
        request_id: str | None = None,
    ) -> None:
        super().__init__(*args)
        self.note, self.usage, self.model, self.request_id = note, usage, model, request_id


class LLMTimeout(LLMError):
    """No complete answer within the time limit."""


class LLMUnavailable(LLMError):
    """A temporary failure, such as a rate limit or a server error."""


class LLMRejected(LLMError):
    """A permanent failure, such as bad credentials or an invalid request."""


class FinishReason(StrEnum):
    COMPLETE = "COMPLETE"
    TRUNCATED = "TRUNCATED"  # The output token limit was reached.
    REFUSED = "REFUSED"


class ToolSpec(Model):
    """A tool as offered to a model."""

    name: Text
    description: Text
    input_schema: dict


class ToolCall(Model):
    """A request to run a tool. Nothing in it is trusted, so it stays plain text here."""

    call_id: str
    name: str
    arguments: str  # JSON text as the model wrote it. The tool validates it.


class ToolReply(Model):
    call_id: str
    content: Text
    is_error: bool


class ToolTurn(Model):
    """One past model turn that asked for tools, with one reply per call."""

    text: str
    tool_calls: tuple[ToolCall, ...]
    replies: tuple[ToolReply, ...]
    # What the provider wants back unchanged, such as reasoning blocks. Never read by us,
    # never saved. Its tokens count as input again; the number is an upper bound.
    opaque: tuple[Any, ...] = Field((), exclude=True, repr=False)
    opaque_tokens: Count = Field(0, exclude=True)


class LLMRequest(Model):
    """The final answer must follow ``output_schema``, with or without tools."""

    system: Text
    user: Text
    output_schema: dict
    max_output_tokens: int
    timeout_s: float
    tools: tuple[ToolSpec, ...] = ()
    turns: tuple[ToolTurn, ...] = ()  # What happened after the user message, oldest first.


class LLMResponse(Model):
    text: str
    finish_reason: FinishReason = FinishReason.COMPLETE
    usage: TokenUsage | None = None
    model: Text | None = None  # The exact model version the provider reports.
    tool_calls: tuple[ToolCall, ...] = ()  # If any, ``text`` is not a final answer.
    opaque: tuple[Any, ...] = Field((), exclude=True, repr=False)  # See ``ToolTurn``.
    request_id: Text | None = None
    note: Text | None = None  # The adapter's own words, for example a refusal category.
    timing: ServerTiming | None = None


class LLMClient(Protocol):
    """One model call. Retries, limits and validation belong to the caller.

    An adapter enforces ``timeout_s``, makes a single attempt per call and raises
    only ``LLMError`` subclasses for expected failures.
    """

    model_id: str
    origin: ExecutionOrigin
    pricing: Pricing | None  # None means that no external service charges for calls.
    provider: str  # "fake", "anthropic" or "ollama"
    runtime: LocalRuntime | None

    def complete(self, request: LLMRequest) -> LLMResponse: ...


class FakeLLM:
    """Deterministic stand-in for tests and offline plumbing. It analyses nothing.

    By default it escalates every case with the same text, so its output cannot be
    mistaken for judgment. Offered tools, it first calls them in a fixed order. Tests
    and scenarios pass a script of responses or errors instead.
    """

    model_id = f"{FAKE_MODEL_PREFIX}deterministic-v1"
    origin = ExecutionOrigin.SIMULATED
    pricing = None
    provider = "fake"
    runtime = None

    def __init__(self, script: Iterable[str | LLMResponse | Exception] | None = None) -> None:
        self._script = None if script is None else list(script)
        self.requests: list[LLMRequest] = []

    def complete(self, request: LLMRequest) -> LLMResponse:
        self.requests.append(request)
        if self._script is None:
            calls = self._fixed_calls(request) if request.tools else ()
            return LLMResponse(text="" if calls else self._fixed_answer(request), tool_calls=calls)
        if not self._script:
            raise AssertionError("the fake model was called more often than scripted")
        step = self._script.pop(0)
        if isinstance(step, Exception):
            raise step
        return step if isinstance(step, LLMResponse) else LLMResponse(text=step)

    @staticmethod
    def _fixed_calls(request: LLMRequest) -> tuple[ToolCall, ...]:
        """The same steps for every case: overview, events, every document, open requirements."""
        step = len(request.turns)
        if step == 0:
            wanted = [("get_case", {}), ("get_policy", {})]
        elif step == 1:
            wanted = [
                (tool.name, {})
                for tool in request.tools
                if tool.name.endswith("_events")
            ]
        elif step == 2:
            overview = json.loads(request.turns[0].replies[0].content)["data"]
            wanted = [
                ("get_evidence_document", {"evidence_id": doc["evidence_id"]})
                for doc in overview["document_index"]
            ]
        elif step == 3 and any(tool.name == "record_assessment" for tool in request.tools):
            note = {"status": "MISSING", "evidence_refs": [], "explanation": "Simulated."}
            entries = json.loads(request.user)["assessment"]["entries"]
            wanted = [
                ("record_assessment", {"requirement_id": entry["requirement_id"], **note})
                for entry in entries
                if entry["status"] == "UNEVALUATED"
            ]
        else:
            wanted = []
        return tuple(
            ToolCall(call_id=f"call-{step + 1}-{n}", name=name, arguments=json.dumps(arguments))
            for n, (name, arguments) in enumerate(wanted, start=1)
        )

    @staticmethod
    def _fixed_answer(request: LLMRequest) -> str:
        user = json.loads(request.user)
        case_id = user.get("dispute", user)["case_id"]
        answer = {
            "case_id": case_id,
            "recommended_action": "ESCALATE",
            "reason_codes": ["MISSING_CRITICAL_EVIDENCE"],
            "claims": [
                {
                    "statement": "Simulated output. The case was not analysed.",
                    "evidence_refs": [{"source_id": case_id, "field": "claim_text"}],
                    "policy_refs": [],
                }
            ],
            "contradictions": [],
            "missing_evidence": [],
            "next_actions": ["Review the case manually. A test adapter wrote this text."],
            "draft_response": None,
        }
        return json.dumps(answer)
