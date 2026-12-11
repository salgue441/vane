"""Usage recorders: in-memory accumulation and cost attribution."""

import dataclasses
import threading
from dataclasses import dataclass
from decimal import Decimal

from vane_models.domain.pricing import PriceTable
from vane_models.domain.usage import UsageEvent
from vane_models.ports.usage import UsageRecorder


@dataclass(frozen=True, slots=True)
class UsageTotals:
    """Sums over recorded calls."""

    calls: int = 0
    errors: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: float = 0.0
    cost: Decimal = Decimal(0)


class InMemoryUsageRecorder:
    """Thread-safe recorder that keeps every event and their running totals."""

    def __init__(self) -> None:
        """Create an empty recorder."""
        self._lock = threading.Lock()
        self._events: list[UsageEvent] = []

    def record(self, event: UsageEvent) -> None:
        """Store one event."""
        with self._lock:
            self._events.append(event)

    def events(self) -> list[UsageEvent]:
        """Return a copy of the recorded events, oldest first."""
        with self._lock:
            return list(self._events)

    def totals(self) -> UsageTotals:
        """Return sums over everything recorded since creation or the last drain."""
        return _sum(self.events())

    def drain(self) -> UsageTotals:
        """Return the totals and forget the events, e.g. at the end of one query."""
        with self._lock:
            events, self._events = self._events, []
        return _sum(events)


def _sum(events: list[UsageEvent]) -> UsageTotals:
    return UsageTotals(
        calls=len(events),
        errors=sum(1 for e in events if e.error is not None),
        input_tokens=sum(e.usage.input_tokens for e in events),
        output_tokens=sum(e.usage.output_tokens for e in events),
        latency_ms=sum(e.latency_ms for e in events),
        cost=sum((e.cost or Decimal(0) for e in events), Decimal(0)),
    )


class CostingRecorder:
    """Adds the cost from a price table to each event before forwarding it."""

    def __init__(self, inner: UsageRecorder, prices: PriceTable) -> None:
        """Create the recorder around ``inner``."""
        self._inner = inner
        self._prices = prices

    def record(self, event: UsageEvent) -> None:
        """Price ``event`` and forward it."""
        cost = self._prices.cost(event.provider, event.model, event.usage)
        self._inner.record(dataclasses.replace(event, cost=cost))
