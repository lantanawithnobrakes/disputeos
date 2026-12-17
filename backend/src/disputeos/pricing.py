"""Prices of a model and what a call costs at those prices.

Prices are assumptions copied from a public page on a stated date. Amounts are integers
in millionths of a US dollar, always rounded up. This estimates a bill; it is not one.
"""

from datetime import date
from decimal import Decimal
from typing import Annotated

from pydantic import Field, StringConstraints

from disputeos.results import CallCost, CostBasis, TokenUsage
from disputeos.schemas import Model, Text

# US dollars per million tokens, as text so that no binary fraction is involved.
Rate = Annotated[str, StringConstraints(pattern=r"^\d{1,4}(\.\d{1,3})?$")]


def _per_thousand(rate: str) -> int:
    """Millionths of a dollar for 1,000 tokens. Exact, because a rate has three decimals."""
    return int(Decimal(rate) * 1000)


class Pricing(Model):
    input_usd_per_mtok: Rate
    cache_write_usd_per_mtok: Rate  # The dearest kind of cache write.
    cache_read_usd_per_mtok: Rate
    output_usd_per_mtok: Rate
    source: Text
    checked_on: date
    # Tokens a provider may add to a call, such as its own instructions for tools.
    overhead_tokens_per_call: Annotated[int, Field(ge=0)]

    def _microusd(self, input_: int, written: int, read: int, output: int) -> int:
        total = (
            input_ * _per_thousand(self.input_usd_per_mtok)
            + written * _per_thousand(self.cache_write_usd_per_mtok)
            + read * _per_thousand(self.cache_read_usd_per_mtok)
            + output * _per_thousand(self.output_usd_per_mtok)
        )
        return -(-total // 1000)

    def reserve(self, input_tokens: int, output_tokens: int) -> int:
        """The most a call can cost: all input at the dearest input price."""
        return max(
            self._microusd(input_tokens, 0, 0, output_tokens),
            self._microusd(0, input_tokens, 0, output_tokens),
        )

    def charge(self, reserved_microusd: int, usage: TokenUsage | None) -> CallCost:
        if usage is None:
            charged, basis = reserved_microusd, CostBasis.RESERVATION
        else:
            read, written = usage.cache_read_tokens, usage.cache_write_tokens
            plain = usage.input_tokens - read - written
            charged = self._microusd(plain, written, read, usage.output_tokens)
            basis = CostBasis.REPORTED_USAGE
        return CallCost(
            reserved_microusd=reserved_microusd, charged_microusd=charged, basis=basis
        )


def microusd(amount: str) -> int:
    """A dollar amount such as "5.00" in millionths."""
    return int(Decimal(amount) * 1_000_000)


def usd(amount_microusd: int) -> str:
    return f"{Decimal(amount_microusd) / 1_000_000:.6f}"
