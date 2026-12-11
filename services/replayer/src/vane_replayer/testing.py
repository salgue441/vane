"""Builders and test doubles for code that depends on the replayer's ports."""

import json
from collections.abc import Mapping, Sequence
from contextlib import AbstractContextManager, nullcontext
from dataclasses import replace
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, cast
from uuid import UUID

from vane_replayer.domain.events import Scalar
from vane_replayer.domain.ids import derive_id
from vane_replayer.domain.progress import Progress
from vane_replayer.domain.rows import (
    EntryStatus,
    LapRow,
    PitStopRow,
    Row,
    SessionEntryRow,
    SessionRow,
    SessionStatus,
    SessionType,
)
from vane_replayer.domain.tables import Table
from vane_replayer.domain.telemetry import Sample

_FIXTURES = Path(__file__).parents[2] / "tests" / "fixtures"
WEEKEND_FIXTURE = _FIXTURES / "weekend"
SYNTHETIC_OPENF1 = _FIXTURES / "openf1_synthetic"
"""Hand-written data in the shape of OpenF1's, aimed at the weekend fixture's race."""


def synthetic_records(name: str) -> list[dict[str, object]]:
    """Read one file of the synthetic OpenF1 fixture."""
    records: list[dict[str, object]] = json.loads((SYNTHETIC_OPENF1 / f"{name}.json").read_text())
    return records


def make_session(
    ref: str = "session_race", session_type: SessionType = SessionType.R, number: int = 1
) -> SessionRow:
    """Build a scheduled session row."""
    return SessionRow(
        id=derive_id(ref),
        source_ref=ref,
        round_id=derive_id("round"),
        type=session_type,
        number=number,
        starts_at=None,
        scheduled_laps=None,
        status=SessionStatus.SCHEDULED,
    )


def make_entry(ref: str, session: SessionRow, *, grid: int, position: int) -> SessionEntryRow:
    """Build a classified entry as the dump would hold it."""
    return SessionEntryRow(
        id=derive_id(ref),
        source_ref=ref,
        session_id=session.id,
        driver_id=derive_id(f"driver_{ref}"),
        team_id=derive_id(f"team_{ref}"),
        car_number=grid,
        grid=grid,
        position=position,
        is_classified=True,
        status=EntryStatus.FINISHED,
        points=Decimal(25 if position == 1 else 0),
        time_ms=5_400_000 + position,
        laps_completed=3,
        fastest_lap_rank=position,
        is_final=True,
    )


def make_lap(
    entry: SessionEntryRow, number: int, time_ms: int | None, position: int | None = None
) -> LapRow:
    """Build a lap of an entry."""
    ref = f"lap_{entry.source_ref}_{number}"
    return LapRow(
        id=derive_id(ref),
        source_ref=ref,
        session_entry_id=entry.id,
        lap_number=number,
        position=position,
        lap_time_ms=time_ms,
        is_deleted=False,
    )


def make_pit_stop(entry: SessionEntryRow, stop_number: int, lap_number: int | None) -> PitStopRow:
    """Build a pit stop of an entry."""
    ref = f"pit_{entry.source_ref}_{stop_number}"
    return PitStopRow(
        id=derive_id(ref),
        source_ref=ref,
        session_entry_id=entry.id,
        lap_number=lap_number,
        stop_number=stop_number,
        duration_ms=22_000,
        local_time="15:00:00",
    )


class FakeStore:
    """An in-memory operational store that logs every write."""

    def __init__(self) -> None:
        """Start empty."""
        self.rows: dict[tuple[Table, UUID], Row] = {}
        self.log: list[tuple[str, Table, UUID]] = []
        self.batch_sizes: list[int] = []
        self.session_statuses: dict[UUID, list[str]] = {}
        self.drift_history: list[Table | None] = []

    def upsert(self, table: Table, rows: Sequence[Row]) -> None:
        """Insert or overwrite rows by id."""
        self.batch_sizes.append(len(rows))
        for row in rows:
            self.rows[(table, row.id)] = row
            if isinstance(row, SessionRow):
                self.session_statuses.setdefault(row.id, []).append(row.status)
            self.log.append(("upsert", table, row.id))

    def update(self, table: Table, row_id: UUID, changes: Mapping[str, Scalar]) -> None:
        """Change columns of an existing row."""
        self.rows[(table, row_id)] = replace(cast("Any", self.rows[(table, row_id)]), **changes)
        if "status" in changes and table is Table.SESSIONS:
            self.session_statuses.setdefault(row_id, []).append(str(changes["status"]))
        self.log.append(("update", table, row_id))

    def set_drift(self, target: Table | None) -> None:
        """Record which table should have the drift column."""
        self.drift_history.append(target)

    def transaction(self) -> AbstractContextManager[object]:
        """Do nothing: every write is immediately visible."""
        return nullcontext()

    def table(self, table: Table) -> list[Row]:
        """Return the rows of one table."""
        return [row for (name, _), row in self.rows.items() if name is table]

    def writes(self, kind: str, table: Table) -> int:
        """Count logged writes of one kind to one table."""
        return sum(1 for entry in self.log if entry[:2] == (kind, table))


class MemoryProgress:
    """A progress store that keeps the position in memory."""

    def __init__(self) -> None:
        """Start with no saved position."""
        self.position: Progress | None = None

    def load(self) -> Progress | None:
        """Return the saved position."""
        return self.position

    def save(self, progress: Progress) -> None:
        """Replace the saved position."""
        self.position = progress


class ReplayInterrupted(Exception):  # noqa: N818 - a signal, not an error condition
    """Raised by ``RecordingSleeper`` to simulate a crash."""


class RecordingSleeper:
    """A sleeper that records waits instead of waiting."""

    def __init__(self, crash_after: int | None = None) -> None:
        """Record waits; raise ``ReplayInterrupted`` on the call after ``crash_after``."""
        self.waits: list[float] = []
        self._crash_after = crash_after

    def sleep(self, seconds: float) -> None:
        """Record a wait."""
        if self._crash_after is not None and len(self.waits) >= self._crash_after:
            raise ReplayInterrupted
        self.waits.append(seconds)


class StepClock:
    """A clock that advances one second per reading."""

    def __init__(self) -> None:
        """Start at zero."""
        self._now = 0.0

    def monotonic(self) -> float:
        """Return the current reading, then advance."""
        self._now += 1.0
        return self._now


class SyntheticOpenF1:
    """OpenF1 served from the synthetic fixture."""

    def __init__(self, fail_after: int | None = None, without: Sequence[str] = ()) -> None:
        """Raise on the request after ``fail_after``; know nothing about ``without``."""
        self.calls: list[tuple[str, Mapping[str, object], tuple[datetime, datetime] | None]] = []
        self._fail_after = fail_after
        self._without = set(without)

    def everything(self, endpoint: str) -> list[dict[str, object]]:
        """Return every record of an endpoint."""
        return [] if endpoint in self._without else synthetic_records(endpoint)

    def get(
        self,
        endpoint: str,
        params: Mapping[str, object],
        window: tuple[datetime, datetime] | None = None,
    ) -> list[Mapping[str, object]]:
        """Return the records of ``endpoint`` inside ``window``."""
        if self._fail_after is not None and len(self.calls) >= self._fail_after:
            raise ConnectionError("the connection dropped")
        self.calls.append((endpoint, params, window))
        records = self.everything(endpoint)
        if window is None:
            return list(records)
        since, until = window
        return [r for r in records if since <= datetime.fromisoformat(str(r["date"])) < until]


class FakePublisher:
    """Keeps published samples and knows which are not flushed yet."""

    def __init__(self) -> None:
        """Start empty."""
        self.sent: list[Sample] = []
        self.unflushed = 0

    def publish(self, sample: Sample) -> None:
        """Keep a sample."""
        self.sent.append(sample)
        self.unflushed += 1

    def flush(self) -> None:
        """Mark everything delivered."""
        self.unflushed = 0
