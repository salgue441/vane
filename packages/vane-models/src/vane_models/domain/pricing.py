"""Token prices and the cost of a call."""

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal

from vane_models.domain.chat import Usage

_MILLION = Decimal(1_000_000)


@dataclass(frozen=True, slots=True)
class Price:
    """Price of a model in currency units per million tokens."""

    input_per_mtok: Decimal
    output_per_mtok: Decimal

    def __post_init__(self) -> None:
        """Reject negative prices."""
        if self.input_per_mtok < 0 or self.output_per_mtok < 0:
            raise ValueError("prices must be non-negative")


class PriceTable:
    """Looks up prices by ``provider/model``; models not listed are free.

    Local models (Ollama, any self-hosted server) are therefore zero-cost
    without needing an entry.
    """

    def __init__(self, prices: Mapping[str, Price]) -> None:
        """Create the table from entries keyed ``provider/model``."""
        self._prices = dict(prices)

    @staticmethod
    def key(provider: str, model: str) -> str:
        """Return the lookup key for a provider and model."""
        return f"{provider}/{model}"

    def cost(self, provider: str, model: str, usage: Usage) -> Decimal:
        """Cost of ``usage`` on the given model; zero when it has no price."""
        quoted = self.quote(provider, model, usage)
        return Decimal(0) if quoted is None else quoted

    def quote(self, provider: str, model: str, usage: Usage) -> Decimal | None:
        """Cost of ``usage``, or None when the model has no price.

        For reports that must not present a missing price as a free call.
        """
        price = self._prices.get(self.key(provider, model))
        if price is None:
            return None
        return (
            price.input_per_mtok * usage.input_tokens + price.output_per_mtok * usage.output_tokens
        ) / _MILLION
