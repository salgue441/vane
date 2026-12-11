"""Runner metrics in the Prometheus exposition format."""

import math
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime

from prometheus_client import (
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    start_http_server,
)

_CYCLE_BUCKETS = (1, 2.5, 5, 10, 20, 30, 60, 120, 300, 600)


class PrometheusMetrics:
    """``RunnerMetrics`` kept in a Prometheus registry."""

    def __init__(self, registry: CollectorRegistry, now: Callable[[], datetime]) -> None:
        """Register the metrics in ``registry``; ``now`` dates the snapshot's age."""
        self._registry = registry
        self._now = now
        self._published_at: datetime | None = None
        self._cycles = Counter(
            "vane_runner_cycles", "Cycles by outcome.", ["outcome"], registry=registry
        )
        self._duration = Histogram(
            "vane_runner_cycle_duration_seconds",
            "Time to build, score and publish.",
            buckets=_CYCLE_BUCKETS,
            registry=registry,
        )
        age = Gauge(
            "vane_runner_snapshot_age_seconds",
            "Seconds since the current snapshot was published; NaN before the first.",
            registry=registry,
        )
        age.set_function(self._age)

    def cycle_finished(self, outcome: str, seconds: float) -> None:
        """Count the cycle and observe its duration."""
        self._cycles.labels(outcome).inc()
        self._duration.observe(seconds)

    def published(self, at: datetime) -> None:
        """Restart the snapshot's age from ``at``."""
        self._published_at = at

    def _age(self) -> float:
        if self._published_at is None:
            return math.nan
        return (self._now() - self._published_at).total_seconds()

    @contextmanager
    def serving(self, port: int, host: str = "0.0.0.0") -> Iterator[int]:  # noqa: S104 - scraped from the container network
        """Serve ``/metrics`` while the block runs; yield the port in use."""
        server, thread = start_http_server(port, addr=host, registry=self._registry)
        try:
            yield server.server_port
        finally:
            server.shutdown()
            server.server_close()
            thread.join()
