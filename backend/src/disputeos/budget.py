"""A budget for tokens, calls and money, checked before every model call.

Before a call, the worst case is reserved. After it, the reservation is replaced by
the reported usage, or kept in full when usage is unknown, as after a failed call.

This limits what the runner *sends*. It is not a guaranteed spending cap: a
provider may add tokens of its own, bill differently or ignore a limit. A real
integration also needs a limit enforced on the provider's side.
"""

import json

from disputeos.llm import LLMRequest
from disputeos.pricing import usd
from disputeos.results import CallCost, TokenUsage


def reservation_tokens(request: LLMRequest) -> int:
    """Worst case for one call, as far as it can be known without a provider.

    A byte-level tokenizer produces at most one token per UTF-8 byte of input.
    Tokens the provider adds on its side are not included.
    """
    text = request.system + request.user + json.dumps(request.output_schema)
    for part in (*request.tools, *request.turns):
        text += part.model_dump_json()
    opaque = sum(turn.opaque_tokens for turn in request.turns)
    return len(text.encode("utf-8")) + opaque + request.max_output_tokens


class Budget:
    """Running totals. One instance is shared by all calls of an experiment or a run."""

    def __init__(
        self,
        max_tokens: int,
        max_calls: int,
        name: str = "budget",
        max_cost_microusd: int | None = None,
    ) -> None:
        self.name = name
        self.max_tokens, self.max_calls = max_tokens, max_calls
        self.max_cost_microusd = max_cost_microusd
        self.charged_tokens = self.calls = self.charged_microusd = 0
        self.calls_without_usage = self.calls_over_reservation = 0
        self.refused = False  # Set once a call did not fit; nothing more should start.
        self.overrun = False  # A call cost more than its worst case: estimates are wrong.

    def reserve(self, tokens: int, cost_microusd: int = 0) -> bool:
        """Hold the worst case for one call, or refuse it."""
        limit = self.max_cost_microusd
        too_dear = limit is not None and self.charged_microusd + cost_microusd > limit
        too_long = self.charged_tokens + tokens > self.max_tokens
        if self.overrun or too_dear or too_long or self.calls >= self.max_calls:
            self.refused = True
            return False
        self.calls += 1
        self.charged_tokens += tokens
        self.charged_microusd += cost_microusd
        return True

    def settle(self, reserved: int, usage: TokenUsage | None, cost: CallCost | None = None) -> None:
        """Replace a reservation with reported usage. Unknown usage keeps it."""
        if cost is not None:
            self.charged_microusd += cost.charged_microusd - cost.reserved_microusd
            if self.max_cost_microusd is not None:
                self.overrun |= cost.charged_microusd > cost.reserved_microusd
        if usage is None:
            self.calls_without_usage += 1
            return
        used = usage.input_tokens + usage.output_tokens
        self.calls_over_reservation += used > reserved
        self.charged_tokens += used - reserved

    def report(self) -> dict:
        money = {}
        if self.max_cost_microusd is not None:
            money = {
                "max_cost_usd": usd(self.max_cost_microusd),
                "charged_cost_usd": usd(self.charged_microusd),
                "cost_note": "Estimated from recorded prices. The provider's bill decides.",
                "estimate_exceeded": self.overrun,
            }
        return {
            "max_tokens": self.max_tokens,
            "max_calls": self.max_calls,
            "charged_tokens": self.charged_tokens,
            "calls": self.calls,
            "calls_charged_at_reservation": self.calls_without_usage,
            "calls_over_reservation": self.calls_over_reservation,
            **money,
        }
