from collections.abc import Callable
from dataclasses import dataclass

import pytest

from vane_runner.app.loop import RunLoop
from vane_runner.domain.build import BuildResult
from vane_runner.domain.cycle import CyclePorts
from vane_runner.domain.settings import RunnerSettings
from vane_runner.testing import (
    FakeClock,
    FakeShutdown,
    FixedDlq,
    MemoryHealthStore,
    RecordingPublisher,
    ScriptedTransformer,
    SequenceRunIds,
)


class Settings:
    """A stand-in for the settings store whose snapshot tests can swap."""

    def __init__(self, snapshot: RunnerSettings) -> None:
        self.snapshot = snapshot

    def current(self) -> RunnerSettings:
        return self.snapshot


@dataclass
class Rig:
    clock: FakeClock
    shutdown: FakeShutdown
    transformer: ScriptedTransformer
    publisher: RecordingPublisher
    health: MemoryHealthStore
    settings: Settings
    loop: RunLoop


def rig(
    *outcomes: BuildResult | Exception,
    interval: int = 60,
    keep: int = 5,
    stop_after_waits: int | None = None,
    cycle_seconds: float = 0,
    beat: Callable[[], None] = lambda: None,
) -> Rig:
    clock = FakeClock()
    shutdown = FakeShutdown(clock, stop_after_waits=stop_after_waits)
    transformer = ScriptedTransformer(*outcomes)
    transformer.on_build = lambda: clock.advance(cycle_seconds)
    publisher = RecordingPublisher()
    health = MemoryHealthStore()
    ports = CyclePorts(transformer, publisher, health, FixedDlq(), clock, SequenceRunIds())
    settings = Settings(RunnerSettings(interval_seconds=interval, keep_snapshots=keep))
    return Rig(
        clock,
        shutdown,
        transformer,
        publisher,
        health,
        settings,
        RunLoop(ports, settings.current, clock, shutdown, beat),
    )


def test_cycles_start_one_interval_apart() -> None:
    r = rig(interval=60, cycle_seconds=10, stop_after_waits=3)
    starts: list[float] = []

    def build() -> None:
        starts.append(r.clock.monotonic())
        r.clock.advance(10)

    r.transformer.on_build = build

    r.loop.run()

    assert starts == [0, 60, 120]
    assert r.shutdown.waits == [50, 50, 50]


def test_an_overrunning_cycle_is_followed_immediately_without_overlap() -> None:
    r = rig(interval=60, cycle_seconds=90)
    starts: list[float] = []
    ends: list[float] = []

    def build() -> None:
        starts.append(r.clock.monotonic())
        r.clock.advance(90)
        ends.append(r.clock.monotonic())
        if len(starts) == 3:
            r.shutdown.request()

    r.transformer.on_build = build

    cycles = r.loop.run()

    assert cycles == 3
    assert r.shutdown.waits == []
    assert starts == [0, 90, 180]
    assert starts[1:] == ends[:-1]


def test_a_reload_applies_to_the_next_cycle() -> None:
    r = rig(interval=60, keep=5, cycle_seconds=0, stop_after_waits=2)
    reloaded = RunnerSettings(interval_seconds=10, keep_snapshots=2)
    r.shutdown.on_wait = lambda count: (
        setattr(r.settings, "snapshot", reloaded) if count == 1 else None
    )

    r.loop.run()

    assert r.publisher.pruned == [5, 2]
    assert r.shutdown.waits == [60, 10]


def test_settings_are_pinned_for_the_whole_cycle() -> None:
    r = rig(interval=60, keep=5, cycle_seconds=0, stop_after_waits=1)
    r.transformer.on_build = lambda: setattr(
        r.settings, "snapshot", RunnerSettings(interval_seconds=1, keep_snapshots=1)
    )

    r.loop.run()

    assert r.publisher.pruned == [5]
    assert r.shutdown.waits == [60]


def test_a_stop_during_a_cycle_finishes_the_cycle_and_exits() -> None:
    r = rig()
    r.transformer.on_build = r.shutdown.request

    cycles = r.loop.run()

    assert cycles == 1
    assert r.publisher.published
    assert len(r.health.writes) == 1
    assert r.shutdown.waits == []


def test_a_stop_during_the_wait_exits_without_another_cycle() -> None:
    r = rig(stop_after_waits=1)

    assert r.loop.run() == 1
    assert r.transformer.builds == 1


def test_a_stop_requested_before_the_start_runs_nothing() -> None:
    r = rig()
    r.shutdown.request()

    assert r.loop.run() == 0
    assert r.transformer.builds == 0


def test_failed_and_crashing_builds_do_not_stop_the_loop() -> None:
    r = rig(
        RuntimeError("kaboom"),
        BuildResult(success=False, error="red"),
        BuildResult(success=True),
        stop_after_waits=3,
    )

    assert r.loop.run() == 3
    statuses = [h.last_attempt.status.value for h in r.health.writes]
    assert statuses == ["failed", "failed", "success"]


def test_a_failure_to_record_health_is_logged_and_the_loop_continues(
    caplog: pytest.LogCaptureFixture,
) -> None:
    r = rig(stop_after_waits=2)
    r.health.write_error = OSError("disk full")

    assert r.loop.run() == 2
    assert "cycle could not be recorded" in caplog.text


def test_the_loop_beats_before_and_after_every_cycle() -> None:
    events: list[str] = []
    r = rig(stop_after_waits=2, beat=lambda: events.append("beat"))
    r.transformer.on_build = lambda: events.append("build")

    r.loop.run()

    assert events == ["beat", "build", "beat", "beat", "build", "beat"]
