"""The ordered events that replay one session as if it were live.

Order of events, with ``t0`` the session's start:

1. ``t0``: the session goes ``live`` and its entries are inserted with the
   grid known and no classification.
2. Laps, in order of each entry's cumulative elapsed time (ties by the lap's
   position, then lap number). A pit stop follows its lap at the same instant.
3. At the last lap: the entries receive their classification (still not
   final) and the session is ``finished``.
4. ``FINALISATION_DELAY_MS`` later: the entries become final and, after a
   race, the round's reference standings are written.

A lap's elapsed time is the running sum of its entry's lap times. A lap
without a time is never dropped: it advances the entry's clock by the entry's
previous lap time, or by nothing if it has no earlier lap.
"""

import heapq
from collections import defaultdict
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from operator import attrgetter
from uuid import UUID

from vane_replayer.domain.events import Event, Scalar, Update, Upsert
from vane_replayer.domain.rows import (
    DriverStandingRow,
    LapRow,
    PitStopRow,
    SessionEntryRow,
    SessionRow,
    SessionStatus,
    SessionType,
    TeamStandingRow,
)
from vane_replayer.domain.tables import Table

FINALISATION_DELAY_MS = 60_000
"""Simulated time between provisional and final classification."""

_CLASSIFICATION_COLUMNS = (
    "position",
    "is_classified",
    "status",
    "points",
    "time_ms",
    "laps_completed",
    "fastest_lap_rank",
)
_AFTER_LAST = 1_000_000


@dataclass(frozen=True, slots=True)
class SessionData:
    """Everything needed to replay one session, in its final state."""

    session: SessionRow
    entries: Sequence[SessionEntryRow]
    laps: Sequence[LapRow]
    pit_stops: Sequence[PitStopRow]
    standings: Sequence[DriverStandingRow | TeamStandingRow]


@dataclass(frozen=True, slots=True)
class _TimedLap:
    elapsed_ms: int
    lap: LapRow


def _timed_laps(laps: Sequence[LapRow]) -> list[_TimedLap]:
    """Give one entry's laps their elapsed time, in lap-number order."""
    timed: list[_TimedLap] = []
    elapsed = 0
    last_time = 0
    for lap in sorted(laps, key=attrgetter("lap_number")):
        if lap.lap_time_ms is not None:
            last_time = lap.lap_time_ms
        elapsed += last_time
        timed.append(_TimedLap(elapsed, lap))
    return timed


def _merge_key(item: _TimedLap) -> tuple[int, int, int]:
    position = item.lap.position if item.lap.position is not None else _AFTER_LAST
    return (item.elapsed_ms, position, item.lap.lap_number)


def _ordered_laps(laps: Sequence[LapRow]) -> list[_TimedLap]:
    """Merge every entry's laps by elapsed time, keeping each entry's own order."""
    by_entry: dict[UUID, list[LapRow]] = defaultdict(list)
    for lap in laps:
        by_entry[lap.session_entry_id].append(lap)
    streams = [_timed_laps(entry_laps) for entry_laps in by_entry.values()]
    return list(heapq.merge(*streams, key=_merge_key))


def _pits_by_lap(
    pit_stops: Sequence[PitStopRow],
) -> dict[tuple[UUID, int | None], list[PitStopRow]]:
    grouped: dict[tuple[UUID, int | None], list[PitStopRow]] = defaultdict(list)
    for stop in sorted(pit_stops, key=attrgetter("stop_number")):
        grouped[(stop.session_entry_id, stop.lap_number)].append(stop)
    return grouped


def _lap_events(data: SessionData, origin_ms: int) -> tuple[list[Event], int]:
    """Return the lap and pit events, and the elapsed time of the last lap."""
    pits = _pits_by_lap(data.pit_stops)
    events: list[Event] = []
    elapsed = 0
    for item in _ordered_laps(data.laps):
        at_ms = origin_ms + item.elapsed_ms
        events.append(Upsert(at_ms, item.lap))
        key = (item.lap.session_entry_id, item.lap.lap_number)
        events.extend(Upsert(at_ms, stop) for stop in pits.pop(key, ()))
        elapsed = item.elapsed_ms
    orphans = (stop for stops in pits.values() for stop in stops)
    events.extend(Upsert(origin_ms + elapsed, stop) for stop in orphans)
    return events, elapsed


def _initial_entry(entry: SessionEntryRow) -> SessionEntryRow:
    """Return the entry as first seen: grid known, nothing classified yet."""
    return replace(
        entry,
        position=None,
        is_classified=None,
        status=None,
        points=None,
        time_ms=None,
        laps_completed=None,
        fastest_lap_rank=None,
        is_final=False,
    )


def _classification(entry: SessionEntryRow, at_ms: int) -> Update:
    changes: Mapping[str, Scalar] = {name: getattr(entry, name) for name in _CLASSIFICATION_COLUMNS}
    return Update(at_ms, Table.SESSION_ENTRIES, entry.id, changes)


def _session_update(session: SessionRow, status: SessionStatus, at_ms: int) -> Update:
    return Update(at_ms, Table.SESSIONS, session.id, {"status": status})


def build_timeline(data: SessionData, origin_ms: int) -> list[Event]:
    """Build the events that replay a session, in order.

    Args:
        data: The session in its final state.
        origin_ms: When the session starts, in simulated milliseconds. Every
            event's ``at_ms`` is ``origin_ms`` plus its offset.

    Returns:
        The events, with ``at_ms`` never decreasing.

    """
    events: list[Event] = [_session_update(data.session, SessionStatus.LIVE, origin_ms)]
    events.extend(Upsert(origin_ms, _initial_entry(entry)) for entry in data.entries)
    lap_events, elapsed = _lap_events(data, origin_ms)
    events.extend(lap_events)
    end_ms = origin_ms + elapsed
    events.extend(_classification(entry, end_ms) for entry in data.entries)
    events.append(_session_update(data.session, SessionStatus.FINISHED, end_ms))
    events.extend(_finalisation(data, end_ms + FINALISATION_DELAY_MS))
    return events


def _finalisation(data: SessionData, at_ms: int) -> Iterator[Event]:
    for entry in data.entries:
        yield Update(at_ms, Table.SESSION_ENTRIES, entry.id, {"is_final": True})
    if data.session.type is SessionType.R:
        yield from (Upsert(at_ms, standing) for standing in data.standings)
