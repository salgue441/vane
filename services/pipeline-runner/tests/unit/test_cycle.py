from dataclasses import dataclass
from datetime import UTC, datetime

import pytest

from vane_runner.domain.build import BuildResult
from vane_runner.domain.cycle import CyclePorts, CycleResult, run_cycle
from vane_runner.domain.errors import PublishError
from vane_runner.domain.health import Attempt, AttemptStatus, Health, Success
from vane_runner.testing import (
    FakeClock,
    FixedDlq,
    MemoryHealthStore,
    RecordingPublisher,
    ScriptedTransformer,
    SequenceRunIds,
)

PREVIOUS = Health(
    Attempt("old", AttemptStatus.SUCCESS, datetime(2026, 12, 9, tzinfo=UTC), None),
    Success("old", datetime(2026, 12, 9, tzinfo=UTC)),
    {"dim_a": 7},
    {"bad_json": 1},
)


@dataclass
class Rig:
    transformer: ScriptedTransformer
    publisher: RecordingPublisher
    health: MemoryHealthStore
    dlq: FixedDlq
    ports: CyclePorts


def rig(
    *outcomes: BuildResult | Exception,
    previous: Health | None = None,
    dlq: FixedDlq | None = None,
) -> Rig:
    transformer = ScriptedTransformer(*outcomes)
    publisher = RecordingPublisher()
    health = MemoryHealthStore(previous)
    counter = dlq or FixedDlq({"bad_json": 2})
    ports = CyclePorts(transformer, publisher, health, counter, FakeClock(), SequenceRunIds())
    return Rig(transformer, publisher, health, counter, ports)


def test_a_green_build_is_published_pruned_and_recorded() -> None:
    r = rig(BuildResult(success=True, row_counts={"dim_a": 3}))

    result = run_cycle(r.ports, keep_snapshots=4)

    assert isinstance(result, CycleResult)
    assert result.status is AttemptStatus.SUCCESS
    assert r.publisher.published == [result.run_id]
    assert r.publisher.pruned == [4]
    assert (
        result.snapshot
        == r.publisher.publish(result.run_id).parent / f"gold-{result.run_id}.duckdb"
    )
    health = r.health.writes[-1]
    assert health.last_attempt == Attempt(
        result.run_id, AttemptStatus.SUCCESS, result.finished_at, None
    )
    assert health.last_success == Success(result.run_id, result.finished_at)
    assert health.row_counts == {"dim_a": 3}
    assert health.dlq_counts == {"bad_json": 2}


def test_a_failed_build_publishes_nothing_and_keeps_the_last_success() -> None:
    r = rig(BuildResult(success=False, error="test failed: x"), previous=PREVIOUS)

    result = run_cycle(r.ports, keep_snapshots=4)

    assert result.status is AttemptStatus.FAILED
    assert result.error == "test failed: x"
    assert result.snapshot is None
    assert (r.publisher.published, r.publisher.pruned) == ([], [])
    health = r.health.writes[-1]
    assert health.last_attempt.status is AttemptStatus.FAILED
    assert health.last_attempt.error == "test failed: x"
    assert health.last_success == PREVIOUS.last_success
    assert health.row_counts == {"dim_a": 7}


def test_a_failed_publish_is_recorded_and_does_not_prune() -> None:
    r = rig(BuildResult(success=True, row_counts={"a": 1}), previous=PREVIOUS)
    r.publisher.publish_error = PublishError("disk full")

    result = run_cycle(r.ports, keep_snapshots=4)

    assert result.status is AttemptStatus.FAILED
    assert result.error == "disk full"
    assert r.publisher.pruned == []
    health = r.health.writes[-1]
    assert health.last_success == PREVIOUS.last_success
    assert health.row_counts == {"dim_a": 7}


@pytest.mark.parametrize("where", ["build", "publish"])
def test_unexpected_errors_are_recorded_as_a_failed_attempt(where: str) -> None:
    r = rig(RuntimeError("kaboom") if where == "build" else BuildResult(success=True))
    if where == "publish":
        r.publisher.publish_error = KeyError("surprise")

    result = run_cycle(r.ports, keep_snapshots=4)

    assert result.status is AttemptStatus.FAILED
    assert result.error is not None
    assert "unexpected" in result.error
    assert r.health.writes[-1].last_attempt.status is AttemptStatus.FAILED


def test_a_failing_prune_does_not_fail_a_published_cycle() -> None:
    r = rig(BuildResult(success=True))
    r.publisher.prune_error = OSError("read-only")

    result = run_cycle(r.ports, keep_snapshots=4)

    assert result.status is AttemptStatus.SUCCESS
    assert r.health.writes[-1].last_attempt.status is AttemptStatus.SUCCESS


def test_unreadable_dlq_statistics_keep_the_previous_counts() -> None:
    r = rig(BuildResult(success=True), previous=PREVIOUS, dlq=FixedDlq(error=OSError("s3 down")))

    result = run_cycle(r.ports, keep_snapshots=4)

    assert result.status is AttemptStatus.SUCCESS
    assert r.health.writes[-1].dlq_counts == {"bad_json": 1}


def test_health_is_written_on_every_attempt() -> None:
    r = rig(BuildResult(success=False, error="x"), BuildResult(success=True))

    run_cycle(r.ports, keep_snapshots=1)
    run_cycle(r.ports, keep_snapshots=1)

    assert [h.last_attempt.status for h in r.health.writes] == [
        AttemptStatus.FAILED,
        AttemptStatus.SUCCESS,
    ]


def test_run_id_and_finish_time_come_from_the_injected_ports() -> None:
    r = rig()

    result = run_cycle(r.ports, keep_snapshots=1)

    assert result.run_id == SequenceRunIds().next_id()
    assert result.finished_at == FakeClock().now()


def test_a_health_write_failure_escapes_so_the_caller_can_log_it() -> None:
    r = rig()
    r.health.write_error = OSError("disk full")

    with pytest.raises(OSError, match="disk full"):
        run_cycle(r.ports, keep_snapshots=1)
