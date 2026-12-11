"""Accounting values for chat calls."""

from dataclasses import dataclass
from decimal import Decimal

from vane_models.domain.chat import Usage


@dataclass(frozen=True, slots=True)
class UsageEvent:
    """One chat call as seen by the accounting layer.

    Attributes:
        provider: Adapter name, or empty when the call failed before one answered.
        model: Model name.
        usage: Tokens consumed; zero for failed calls.
        latency_ms: Wall-clock duration of the call.
        error: Name of the error class when the call failed, else None.
        cost: Cost of the call when a price table is in use, else None.

    """

    provider: str
    model: str
    usage: Usage
    latency_ms: float
    error: str | None = None
    cost: Decimal | None = None
