"""Consumer metrics in the Prometheus exposition format."""

from collections.abc import Iterator
from contextlib import contextmanager

from prometheus_client import CollectorRegistry, Counter, Histogram, start_http_server


class PrometheusMetrics:
    """``ConsumerMetrics`` kept in a Prometheus registry."""

    def __init__(self, registry: CollectorRegistry | None = None) -> None:
        """Register the metrics in ``registry`` (default: a new one)."""
        self._registry = registry or CollectorRegistry()
        self._validated = Counter(
            "vane_consumer_events_validated",
            "Events validated and written to Bronze.",
            ["stream"],
            registry=self._registry,
        )
        self._quarantined = Counter(
            "vane_consumer_events_quarantined",
            "Events delivered to the dead-letter queue.",
            ["stream", "reason"],
            registry=self._registry,
        )
        self._flush_seconds = Histogram(
            "vane_consumer_flush_seconds",
            "Time to deliver one flush and commit its offsets.",
            registry=self._registry,
        )
        self._flush_failures = Counter(
            "vane_consumer_flush_failures",
            "Flushes that did not deliver everything.",
            registry=self._registry,
        )

    def validated(self, stream: str, count: int) -> None:
        """Count validated events."""
        self._validated.labels(stream).inc(count)

    def quarantined(self, stream: str, reason: str, count: int) -> None:
        """Count quarantined events."""
        self._quarantined.labels(stream, reason).inc(count)

    def flushed(self, seconds: float) -> None:
        """Observe the duration of a flush."""
        self._flush_seconds.observe(seconds)

    def flush_failed(self) -> None:
        """Count a failed flush."""
        self._flush_failures.inc()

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
