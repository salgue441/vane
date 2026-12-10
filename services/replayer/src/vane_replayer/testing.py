"""Builders and test doubles for code that depends on the replayer's ports."""

from decimal import Decimal

from vane_replayer.domain.ids import derive_id
from vane_replayer.domain.rows import (
    EntryStatus,
    LapRow,
    PitStopRow,
    SessionEntryRow,
    SessionRow,
    SessionStatus,
    SessionType,
)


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
