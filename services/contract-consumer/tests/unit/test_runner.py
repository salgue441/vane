import threading
from collections.abc import Callable

import pytest

from vane_config.domain.store import SettingsStore
from vane_config.testing import StubSource
from vane_consumer.app.ingest import IngestDeps, IngestService
from vane_consumer.app.runner import run
from vane_consumer.domain.messages import TopicPartition
from vane_consumer.domain.normaliser import Normaliser
from vane_consumer.domain.settings import ConsumerSettings
from vane_consumer.testing import (
    CIRCUITS,
    FakeBronzeSink,
    FakeClock,
    FakeDeadLetterSink,
    FakeSource,
    circuit_row,
    envelope,
    message,
)
from vane_contracts.catalog import default_registry

P0 = TopicPartition(CIRCUITS, 0)


def make(count: int, **settings: object) -> tuple[IngestService, FakeSource, FakeBronzeSink]:
    source = FakeSource([message(i, envelope("c", circuit_row(i))) for i in range(count)], 1)
    bronze = FakeBronzeSink()
    registry = default_registry()
    deps = IngestDeps(
        source,
        bronze,
        FakeDeadLetterSink(),
        FakeClock(),
        registry,
        Normaliser.from_registry(registry),
    )
    store = SettingsStore(
        ConsumerSettings, StubSource({"max_rows": 100, "max_seconds": 60, **settings})
    )
    return IngestService(deps, store), source, bronze


def stop_after(polls: int, source: FakeSource) -> Callable[[], bool]:
    stop = threading.Event()

    def on_poll() -> None:
        if source.polls >= polls:
            stop.set()

    source.on_poll = on_poll
    return stop.is_set


def test_a_stop_request_flushes_commits_and_closes() -> None:
    service, source, bronze = make(3)
    code = run(service, stop_after(3, source))
    assert code == 0
    assert len(bronze.objects) == 1
    assert source.commits == [{P0: 3}]
    assert source.closed


def test_nothing_is_polled_once_a_stop_is_requested() -> None:
    service, source, _ = make(3)
    code = run(service, lambda: True)
    assert code == 0
    assert source.polls == 0
    assert source.closed


def test_a_stop_during_a_sink_outage_exits_non_zero_without_committing() -> None:
    service, source, bronze = make(2)
    bronze.failures = 5
    code = run(service, stop_after(2, source))
    assert code == 1
    assert source.commits == []
    assert source.closed


def test_an_aborted_service_exits_non_zero_after_one_last_attempt() -> None:
    service, source, bronze = make(1, max_rows=1, max_flush_failures=1)
    bronze.failures = 1
    code = run(service, lambda: False)
    assert code == 1
    assert source.closed
    assert source.commits == [{P0: 1}]


def test_an_unexpected_error_still_closes_the_source() -> None:
    service, source, _ = make(1)

    def explode() -> None:
        msg = "broker gone"
        raise RuntimeError(msg)

    source.on_poll = explode
    with pytest.raises(RuntimeError, match="broker gone"):
        run(service, lambda: False)
    assert source.closed


def test_the_heartbeat_beats_once_per_iteration() -> None:
    service, source, _ = make(3)
    beats: list[int] = []
    run(service, stop_after(3, source), lambda: beats.append(source.polls))
    assert beats == [0, 1, 2]
