"""The season's sessions as ordered, replayable event lists."""

import heapq
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from operator import attrgetter
from uuid import UUID

from vane_replayer.app.catalog import Catalog, Scope
from vane_replayer.app.recordings import Recording
from vane_replayer.app.telemetry_feed import SessionTelemetry
from vane_replayer.domain.events import Event, Upsert
from vane_replayer.domain.openf1 import entries_by_number
from vane_replayer.domain.openf1_events import OpenF1Session, recorded_events
from vane_replayer.domain.rows import (
    DriverStandingRow,
    RoundRow,
    SeasonRow,
    SessionRow,
    SessionStatus,
    TeamStandingRow,
)
from vane_replayer.domain.telemetry import TelemetryContext
from vane_replayer.domain.timeline import SessionData, build_timeline

OPENING_LEAD_MS = 1_000
"""Simulated time between a round being announced and its first session."""


@dataclass(frozen=True, slots=True)
class ScheduledSession:
    """One session's events, with the key progress is recorded under.

    Attributes:
        ref: Source reference of the session.
        events: The events to apply, in order.
        telemetry: The session's telemetry, when it was downloaded.

    """

    ref: str
    events: tuple[Event, ...]
    telemetry: SessionTelemetry | None = None


def _group[T](items: Iterable[T], key: Callable[[T], UUID]) -> dict[UUID, list[T]]:
    grouped: dict[UUID, list[T]] = defaultdict(list)
    for item in items:
        grouped[key(item)].append(item)
    return grouped


def _epoch_ms(moment: datetime) -> int:
    return round(moment.timestamp() * 1000)


class _SeasonData:
    """The final-state rows of a season, grouped for building timelines."""

    def __init__(self, catalog: Catalog, scope: Scope) -> None:
        entries = catalog.entry_rows(scope, is_final=True)
        session_of_entry = {entry.id: entry.session_id for entry in entries}
        pit_lap_numbers: dict[str, int] = {}
        numbering = catalog.lap_numbering(scope)
        laps = catalog.lap_rows(scope, numbering, pit_lap_numbers)
        self.seasons = {s.id: s for s in catalog.season_rows(scope)}
        self.rounds = {r.id: r for r in catalog.round_rows(scope)}
        self.sessions = catalog.session_rows(scope, finished=True)
        self.entries = _group(entries, lambda e: e.session_id)
        self.laps = _group(laps, lambda lap: session_of_entry[lap.session_entry_id])
        pits = catalog.pit_rows(scope, pit_lap_numbers)
        self.pits = _group(pits, lambda p: session_of_entry[p.session_entry_id])
        standings: list[DriverStandingRow | TeamStandingRow] = [
            *catalog.driver_standing_rows(scope),
            *catalog.team_standing_rows(scope),
        ]
        self.standings = _group(standings, lambda s: s.round_id)
        self.sessions_of_round = _group(self.sessions, lambda s: s.round_id)

    def session_data(self, session: SessionRow) -> SessionData:
        """Collect everything one session replays."""
        return SessionData(
            session=session,
            entries=self.entries.get(session.id, []),
            laps=self.laps.get(session.id, []),
            pit_stops=self.pits.get(session.id, []),
            standings=self.standings.get(session.round_id, []),
        )

    def opening(self, round_row: RoundRow, at_ms: int) -> list[Event]:
        """Announce a round: its season, the round and all its sessions, scheduled."""
        season: SeasonRow = self.seasons[round_row.season_id]
        scheduled = [Upsert(at_ms, _scheduled(s)) for s in self.sessions_of_round[round_row.id]]
        return [Upsert(at_ms, season), Upsert(at_ms, round_row), *scheduled]


def _scheduled(session: SessionRow) -> SessionRow:
    return SessionRow(
        id=session.id,
        source_ref=session.source_ref,
        round_id=session.round_id,
        type=session.type,
        number=session.number,
        starts_at=session.starts_at,
        scheduled_laps=session.scheduled_laps,
        status=SessionStatus.SCHEDULED,
    )


def _start_order(data: _SeasonData) -> list[SessionRow]:
    def key(session: SessionRow) -> tuple[bool, float, int, int]:
        started = session.starts_at.timestamp() if session.starts_at else 0.0
        number = data.rounds[session.round_id].number
        return (session.starts_at is None, started, number, session.number)

    return sorted(data.sessions, key=key)


def _session_events(
    data: _SeasonData, session: SessionRow, origin_ms: int, *, first_of_round: bool
) -> list[Event]:
    events: list[Event] = []
    if first_of_round:
        round_row = data.rounds[session.round_id]
        events.extend(data.opening(round_row, origin_ms - OPENING_LEAD_MS))
    if session.status is SessionStatus.FINISHED:
        events.extend(build_timeline(data.session_data(session), origin_ms))
    return events


def _recorded(
    data: _SeasonData, session: SessionRow, origin_ms: int, recording: Recording
) -> tuple[list[Event], SessionTelemetry]:
    """Return what a recording adds to a session: database events and telemetry."""
    entries = entries_by_number(data.entries.get(session.id, []))
    events = recorded_events(
        OpenF1Session(
            session_key=recording.meta.session_key,
            session_id=session.id,
            entries=entries,
            times=recording.times,
            origin_ms=origin_ms,
            stints=recording.records("stints"),
            race_control=recording.records("race_control"),
            weather=recording.records("weather"),
        )
    )
    drivers = {number: entry.driver_id for number, entry in entries.items()}
    context = TelemetryContext(session.id, drivers, recording.times, origin_ms)
    return events, SessionTelemetry(recording, context)


def build_schedule(
    catalog: Catalog, scope: Scope, recordings: Mapping[str, Recording] | None = None
) -> list[ScheduledSession]:
    """Build the replay of every session in scope, in start order.

    The first session of each round also announces the season, the round and
    all the round's sessions as ``scheduled``. A cancelled session is only
    announced. A session without a start time starts when the previous one did.
    A recorded session also replays its stints, race control messages and
    weather, merged into its events by time.

    Args:
        catalog: The dump's indexed small tables.
        scope: The seasons to replay.
        recordings: Downloaded sessions by source reference.

    """
    data = _SeasonData(catalog, scope)
    scheduled: list[ScheduledSession] = []
    announced: set[UUID] = set()
    origin_ms = 0
    for session in _start_order(data):
        if session.starts_at is not None:
            origin_ms = _epoch_ms(session.starts_at)
        first = session.round_id not in announced
        announced.add(session.round_id)
        events = _session_events(data, session, origin_ms, first_of_round=first)
        telemetry = None
        recording = (recordings or {}).get(session.source_ref)
        if recording and session.status is SessionStatus.FINISHED:
            extra, telemetry = _recorded(data, session, origin_ms, recording)
            events = list(heapq.merge(events, extra, key=attrgetter("at_ms")))
        scheduled.append(ScheduledSession(session.source_ref, tuple(events), telemetry))
    return scheduled
