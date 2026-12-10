"""The dump's small tables, indexed, and the operational rows derived from them.

The big table, laps, is streamed from the reader whenever it is needed.
"""

from collections.abc import Callable, Iterator
from dataclasses import dataclass

from vane_replayer.domain import mapping, parse
from vane_replayer.domain.numbering import LapNumbering
from vane_replayer.domain.rows import (
    CircuitRow,
    DriverRow,
    DriverStandingRow,
    LapRow,
    PitStopRow,
    RoundRow,
    SeasonRow,
    SessionEntryRow,
    SessionRow,
    SessionStatus,
    SessionType,
    TeamRow,
    TeamStandingRow,
)
from vane_replayer.domain.source import (
    SourceCircuit,
    SourceDriver,
    SourceDriverStanding,
    SourceLap,
    SourcePitStop,
    SourceRound,
    SourceRoundEntry,
    SourceSeason,
    SourceSession,
    SourceSessionEntry,
    SourceTable,
    SourceTeam,
    SourceTeamDriver,
    SourceTeamStanding,
)
from vane_replayer.ports.dump import DumpReader


@dataclass(frozen=True, slots=True)
class Scope:
    """The source ids (as text) of the seasons being loaded and all they contain."""

    seasons: frozenset[str]
    rounds: frozenset[str]
    sessions: frozenset[str]
    entries: frozenset[str]


class Catalog:
    """Everything in the dump except laps, read once and indexed."""

    def __init__(self, reader: DumpReader) -> None:
        """Read the dump's small tables."""
        self._reader = reader
        self.circuits = [SourceCircuit.from_row(r) for r in reader.rows(SourceTable.CIRCUIT)]
        self.drivers = [SourceDriver.from_row(r) for r in reader.rows(SourceTable.DRIVER)]
        self.teams = [SourceTeam.from_row(r) for r in reader.rows(SourceTable.TEAM)]
        self.seasons = [SourceSeason.from_row(r) for r in reader.rows(SourceTable.SEASON)]
        self.rounds = [SourceRound.from_row(r) for r in reader.rows(SourceTable.ROUND)]
        self.sessions = [SourceSession.from_row(r) for r in reader.rows(SourceTable.SESSION)]
        self.entries = [
            SourceSessionEntry.from_row(r) for r in reader.rows(SourceTable.SESSION_ENTRY)
        ]
        self.pit_stops = [SourcePitStop.from_row(r) for r in reader.rows(SourceTable.PIT_STOP)]
        self._index()

    def _index(self) -> None:
        reader = self._reader
        round_entries = [SourceRoundEntry.from_row(r) for r in reader.rows(SourceTable.ROUND_ENTRY)]
        team_drivers = [SourceTeamDriver.from_row(r) for r in reader.rows(SourceTable.TEAM_DRIVER)]
        self.circuit_ids = mapping.api_ids(self.circuits)
        self.driver_ids = mapping.api_ids(self.drivers)
        self.team_ids = mapping.api_ids(self.teams)
        self.season_ids = mapping.api_ids(self.seasons)
        self.round_ids = mapping.api_ids(self.rounds)
        self.session_ids = mapping.api_ids(self.sessions)
        self.entry_ids = mapping.api_ids(self.entries)
        self.round_numbers = mapping.resolve_round_numbers(self.rounds)
        self.parties = mapping.entry_parties(
            round_entries, team_drivers, drivers=self.driver_ids, teams=self.team_ids
        )
        self.places = mapping.session_places(
            self.sessions, self.rounds, round_ids=self.round_ids, season_ids=self.season_ids
        )
        self.session_types = {s.id: SessionType(s.type) for s in self.sessions}

    def scope(self, include_year: Callable[[int], bool]) -> Scope:
        """Select the seasons whose year passes, and everything beneath them."""
        seasons = frozenset(s.id for s in self.seasons if include_year(int(s.year)))
        rounds = frozenset(r.id for r in self.rounds if r.season_id in seasons)
        sessions = frozenset(s.id for s in self.sessions if s.round_id in rounds)
        entries = frozenset(e.id for e in self.entries if e.session_id in sessions)
        return Scope(seasons, rounds, sessions, entries)

    def circuit_rows(self) -> list[CircuitRow]:
        """Map every circuit."""
        return [mapping.map_circuit(s) for s in self.circuits]

    def driver_rows(self) -> list[DriverRow]:
        """Map every driver."""
        return [mapping.map_driver(s) for s in self.drivers]

    def team_rows(self) -> list[TeamRow]:
        """Map every team."""
        return [mapping.map_team(s) for s in self.teams]

    def season_rows(self, scope: Scope) -> list[SeasonRow]:
        """Map the seasons in scope."""
        return [mapping.map_season(s) for s in self.seasons if s.id in scope.seasons]

    def round_rows(self, scope: Scope) -> list[RoundRow]:
        """Map the rounds in scope."""
        return [
            mapping.map_round(
                r,
                seasons=self.season_ids,
                circuits=self.circuit_ids,
                number=self.round_numbers[r.id],
            )
            for r in self.rounds
            if r.id in scope.rounds
        ]

    def session_rows(self, scope: Scope, *, finished: bool) -> list[SessionRow]:
        """Map the sessions in scope.

        With ``finished`` set, every session that took place is ``finished``;
        a cancelled session never leaves ``scheduled``.
        """
        return [
            mapping.map_session(s, rounds=self.round_ids, status=self._status(s, finished=finished))
            for s in self.sessions
            if s.id in scope.sessions
        ]

    @staticmethod
    def _status(session: SourceSession, *, finished: bool) -> SessionStatus:
        if finished and not parse.parse_bool(session.is_cancelled):
            return SessionStatus.FINISHED
        return SessionStatus.SCHEDULED

    def entry_rows(self, scope: Scope, *, is_final: bool) -> list[SessionEntryRow]:
        """Map the session entries in scope with their classification."""
        return [
            mapping.map_session_entry(
                e, sessions=self.session_ids, parties=self.parties, is_final=is_final
            )
            for e in self.entries
            if e.id in scope.entries
        ]

    def driver_standing_rows(self, scope: Scope) -> list[DriverStandingRow]:
        """Map driver standings recorded after races in scope."""
        rows = (
            SourceDriverStanding.from_row(r)
            for r in self._reader.rows(SourceTable.DRIVER_CHAMPIONSHIP)
        )
        return [
            mapping.map_driver_standing(
                s, places=self.places, sessions=self.session_ids, drivers=self.driver_ids
            )
            for s in rows
            if self._is_race_in(scope, s.session_id)
        ]

    def team_standing_rows(self, scope: Scope) -> list[TeamStandingRow]:
        """Map team standings recorded after races in scope."""
        rows = (
            SourceTeamStanding.from_row(r) for r in self._reader.rows(SourceTable.TEAM_CHAMPIONSHIP)
        )
        return [
            mapping.map_team_standing(
                s, places=self.places, sessions=self.session_ids, teams=self.team_ids
            )
            for s in rows
            if self._is_race_in(scope, s.session_id)
        ]

    def _is_race_in(self, scope: Scope, session_id: str) -> bool:
        return session_id in scope.sessions and self.session_types[session_id] is SessionType.R

    def scoped_laps(self, scope: Scope) -> Iterator[SourceLap]:
        """Stream the laps of entries in scope, in file order."""
        for row in self._reader.rows(SourceTable.LAP):
            if row["session_entry_id"] in scope.entries:
                yield SourceLap.from_row(row)

    def lap_numbering(self, scope: Scope) -> LapNumbering:
        """Scan the laps in scope to number those without a number."""
        return LapNumbering.from_laps(self.scoped_laps(scope))

    def lap_rows(
        self, scope: Scope, numbering: LapNumbering, pit_lap_numbers: dict[str, int]
    ) -> Iterator[LapRow]:
        """Stream the laps in scope as rows.

        Laps that pit stops refer to have their number recorded in
        ``pit_lap_numbers``, keyed by source lap id, for ``pit_rows``.
        """
        wanted = {p.lap_id for p in self.pit_stops if p.session_entry_id in scope.entries}
        for lap in self.scoped_laps(scope):
            number = numbering.number_for(lap)
            if lap.id in wanted:
                pit_lap_numbers[lap.id] = number
            yield mapping.map_lap(lap, entries=self.entry_ids, number=number)

    def pit_rows(self, scope: Scope, pit_lap_numbers: dict[str, int]) -> list[PitStopRow]:
        """Map the pit stops in scope, given the lap numbers ``lap_rows`` recorded."""
        return [
            mapping.map_pit_stop(
                p, entries=self.entry_ids, lap_number=pit_lap_numbers.get(p.lap_id)
            )
            for p in self.pit_stops
            if p.session_entry_id in scope.entries
        ]
