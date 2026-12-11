"""One transformation cycle: build, publish on green, prune, always record health."""

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from vane_runner.domain.errors import PublishError
from vane_runner.domain.health import Attempt, AttemptStatus, Health, next_health
from vane_runner.ports.dlq import DlqCounter
from vane_runner.ports.health import HealthStore
from vane_runner.ports.publisher import SnapshotPublisher
from vane_runner.ports.time import Clock, RunIds
from vane_runner.ports.transformer import Transformer

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class CyclePorts:
    """Everything a cycle talks to."""

    transformer: Transformer
    publisher: SnapshotPublisher
    health: HealthStore
    dlq: DlqCounter
    clock: Clock
    run_ids: RunIds


@dataclass(frozen=True, slots=True)
class CycleResult:
    """What one cycle did.

    Attributes:
        run_id: Identifier of the cycle.
        status: ``SUCCESS`` if a snapshot was published, else ``FAILED``.
        error: Why the cycle failed; ``None`` on success.
        row_counts: Rows per Gold model; empty on failure.
        snapshot: The published database file; ``None`` on failure.
        finished_at: When the cycle ended.

    """

    run_id: str
    status: AttemptStatus
    error: str | None
    row_counts: Mapping[str, int]
    snapshot: Path | None
    finished_at: datetime


@dataclass(frozen=True, slots=True)
class _Outcome:
    error: str | None = None
    row_counts: Mapping[str, int] | None = None
    snapshot: Path | None = None


def run_cycle(ports: CyclePorts, keep_snapshots: int) -> CycleResult:
    """Run one cycle.

    Expected failures (the build failed, the publish failed) and unexpected
    exceptions from the build or publish are recorded in the health record
    and returned as a failed result; none of them is raised. Only a failure
    to write the health record itself escapes.

    Args:
        ports: The collaborators of the cycle.
        keep_snapshots: Snapshots to retain after a successful publish.

    Returns:
        The result of the cycle.

    """
    run_id = ports.run_ids.next_id()
    outcome = _guarded(ports, run_id, keep_snapshots)
    finished_at = ports.clock.now()
    status = AttemptStatus.FAILED if outcome.error else AttemptStatus.SUCCESS
    previous = ports.health.read()
    health = next_health(
        previous,
        Attempt(run_id, status, finished_at, outcome.error),
        outcome.row_counts,
        _dlq_counts(ports, previous),
    )
    ports.health.write(health)
    return CycleResult(
        run_id, status, outcome.error, outcome.row_counts or {}, outcome.snapshot, finished_at
    )


def _guarded(ports: CyclePorts, run_id: str, keep_snapshots: int) -> _Outcome:
    try:
        return _build_and_publish(ports, run_id, keep_snapshots)
    except PublishError as error:
        return _Outcome(error=str(error))
    except Exception as error:
        logger.exception("cycle %s failed unexpectedly", run_id)
        return _Outcome(error=f"unexpected {type(error).__name__}: {error}")


def _build_and_publish(ports: CyclePorts, run_id: str, keep_snapshots: int) -> _Outcome:
    build = ports.transformer.build()
    if not build.success:
        return _Outcome(error=build.error or "build failed")
    snapshot = ports.publisher.publish(run_id)
    _prune(ports, keep_snapshots)
    return _Outcome(row_counts=build.row_counts, snapshot=snapshot)


def _prune(ports: CyclePorts, keep_snapshots: int) -> None:
    try:
        ports.publisher.prune(keep_snapshots)
    except OSError:
        logger.exception("pruning old snapshots failed; the new snapshot is published")


def _dlq_counts(ports: CyclePorts, previous: Health | None) -> Mapping[str, int]:
    try:
        return ports.dlq.counts()
    except Exception:
        logger.exception("reading dead-letter counts failed; keeping the previous ones")
        return previous.dlq_counts if previous else {}
