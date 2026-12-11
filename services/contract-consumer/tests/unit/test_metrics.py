import urllib.request

from prometheus_client import CollectorRegistry

from vane_config.domain.store import SettingsStore
from vane_config.testing import StubSource
from vane_consumer.adapters.prometheus import PrometheusMetrics
from vane_consumer.app.ingest import IngestDeps, IngestService
from vane_consumer.domain.bronze import BronzeBatch
from vane_consumer.domain.normaliser import Normaliser
from vane_consumer.domain.settings import ConsumerSettings
from vane_consumer.testing import (
    FakeBronzeSink,
    FakeClock,
    FakeDeadLetterSink,
    FakeSource,
    circuit_row,
    envelope,
    message,
)
from vane_contracts.catalog import default_registry


class SlowBronze(FakeBronzeSink):
    def __init__(self, clock: FakeClock) -> None:
        super().__init__()
        self._clock = clock

    def write(self, batch: BronzeBatch) -> str:
        self._clock.advance(0.25)
        return super().write(batch)


def run(bronze_failures: int = 0) -> CollectorRegistry:
    """Ingest two good events and one bad one, then return the metrics."""
    drifted = {**circuit_row(3), "surprise": 1}
    source = FakeSource(
        [
            message(0, envelope("c", circuit_row(1))),
            message(1, envelope("c", circuit_row(2))),
            message(2, envelope("c", drifted)),
        ]
    )
    clock = FakeClock()
    bronze = SlowBronze(clock)
    bronze.failures = bronze_failures
    registry = CollectorRegistry()
    contracts = default_registry()
    deps = IngestDeps(
        source,
        bronze,
        FakeDeadLetterSink(),
        clock,
        contracts,
        Normaliser.from_registry(contracts),
        PrometheusMetrics(registry),
    )
    settings = SettingsStore(
        ConsumerSettings, StubSource({"max_rows": 1, "flush_retry_backoff_seconds": 0})
    )
    service = IngestService(deps, settings)
    for _ in range(1 + bronze_failures):
        service.run_once()
    return registry


def value(registry: CollectorRegistry, name: str, **labels: str) -> float | None:
    return registry.get_sample_value(name, labels)


def test_validated_events_are_counted_per_stream() -> None:
    assert value(run(), "vane_consumer_events_validated_total", stream="circuits") == 2


def test_quarantined_events_are_counted_by_reason() -> None:
    found = value(
        run(),
        "vane_consumer_events_quarantined_total",
        stream="circuits",
        reason="unknown_field",
    )

    assert found == 1


def test_flush_latency_is_observed() -> None:
    metrics = run()

    assert value(metrics, "vane_consumer_flush_seconds_count") == 1
    assert value(metrics, "vane_consumer_flush_seconds_sum") == 0.25


def test_a_retried_flush_counts_each_event_once_and_the_failure() -> None:
    metrics = run(bronze_failures=2)

    assert value(metrics, "vane_consumer_events_validated_total", stream="circuits") == 2
    assert value(metrics, "vane_consumer_flush_failures_total") == 2
    assert value(metrics, "vane_consumer_flush_seconds_count") == 3


def test_the_metrics_are_served_over_http() -> None:
    metrics = PrometheusMetrics(CollectorRegistry())
    metrics.validated("laps", 5)

    with metrics.serving(0, host="127.0.0.1") as port:
        url = f"http://127.0.0.1:{port}/metrics"
        with urllib.request.urlopen(url, timeout=5) as response:
            body = response.read().decode()

    assert 'vane_consumer_events_validated_total{stream="laps"} 5.0' in body
