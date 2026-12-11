import urllib.request
from datetime import UTC, datetime

from prometheus_client import CollectorRegistry

from vane_runner.adapters.prometheus import PrometheusMetrics
from vane_runner.domain.build import BuildResult
from vane_runner.domain.cycle import CyclePorts, run_cycle
from vane_runner.testing import (
    FakeClock,
    FixedDlq,
    MemoryHealthStore,
    RecordingPublisher,
    ScriptedTransformer,
    SequenceRunIds,
)

NOW = datetime(2026, 12, 10, 10, 0, 0, tzinfo=UTC)


class SlowTransformer(ScriptedTransformer):
    def __init__(self, clock: FakeClock, *outcomes: BuildResult) -> None:
        super().__init__(*outcomes)
        self.on_build = lambda: clock.advance(7)


def setup(*outcomes: BuildResult) -> tuple[CyclePorts, FakeClock, CollectorRegistry]:
    clock = FakeClock(NOW)
    registry = CollectorRegistry()
    ports = CyclePorts(
        SlowTransformer(clock, *outcomes),
        RecordingPublisher(),
        MemoryHealthStore(),
        FixedDlq(),
        clock,
        SequenceRunIds(),
        metrics=PrometheusMetrics(registry, clock.now),
    )
    return ports, clock, registry


def test_cycles_are_counted_by_outcome_with_their_duration() -> None:
    ports, _, registry = setup(BuildResult(success=True), BuildResult(success=False, error="x"))

    run_cycle(ports, 5)
    run_cycle(ports, 5)

    for outcome in ("success", "failed"):
        labels = {"outcome": outcome}
        assert registry.get_sample_value("vane_runner_cycles_total", labels) == 1
    assert registry.get_sample_value("vane_runner_cycle_duration_seconds_count") == 2
    assert registry.get_sample_value("vane_runner_cycle_duration_seconds_sum") == 14


def test_the_snapshot_ages_until_the_next_publish_and_failures_do_not_reset_it() -> None:
    ports, clock, registry = setup(BuildResult(success=True), BuildResult(success=False, error="x"))
    run_cycle(ports, 5)
    clock.advance(100)
    run_cycle(ports, 5)

    assert registry.get_sample_value("vane_runner_snapshot_age_seconds") == 107


def test_without_a_snapshot_there_is_no_age() -> None:
    _, _, registry = setup()

    age = registry.get_sample_value("vane_runner_snapshot_age_seconds")

    assert age is not None
    assert age != age  # noqa: PLR0124 - NaN


def test_the_metrics_are_served_over_http() -> None:
    metrics = PrometheusMetrics(CollectorRegistry(), lambda: NOW)
    metrics.published(NOW)

    with metrics.serving(0, host="127.0.0.1") as port:
        url = f"http://127.0.0.1:{port}/metrics"
        with urllib.request.urlopen(url, timeout=5) as response:
            body = response.read().decode()

    assert "vane_runner_snapshot_age_seconds 0.0" in body
