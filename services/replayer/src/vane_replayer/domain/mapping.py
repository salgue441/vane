"""Pure mapping of dump records to operational rows.

Every function takes typed records and lookups of already-known parents and
returns a row. Nothing here reads files, clocks or the network.

Lookups are mappings from a source row's integer id (as text) to the source's
``api_id``, the stable reference every operational id is derived from.
"""

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol

from vane_replayer.domain import parse
from vane_replayer.domain.ids import derive_id
from vane_replayer.domain.rows import (
    CircuitRow,
    DriverRow,
    DriverStandingRow,
    EntryStatus,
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
    SourceTeam,
    SourceTeamDriver,
    SourceTeamStanding,
)

type ApiIds = Mapping[str, str]

_ENTRY_STATUS_BY_CODE: Mapping[str, EntryStatus] = {
    "0": EntryStatus.FINISHED,
    "1": EntryStatus.LAPPED,
    "10": EntryStatus.ACCIDENT,
    "11": EntryStatus.RETIRED,
    "20": EntryStatus.DISQUALIFIED,
    "30": EntryStatus.DID_NOT_START,
    "40": EntryStatus.DID_NOT_QUALIFY,
    "41": EntryStatus.DID_NOT_PREQUALIFY,
}
_UNNUMBERED_SESSION = 0


class _HasApiId(Protocol):
    @property
    def id(self) -> str: ...

    @property
    def api_id(self) -> str: ...


@dataclass(frozen=True, slots=True)
class EntryParties:
    """The driver, team and car of a round entry, as source references."""

    driver_api_id: str
    team_api_id: str
    car_number: int | None


@dataclass(frozen=True, slots=True)
class SessionPlace:
    """The round and season a session belongs to, as source references."""

    round_api_id: str
    season_api_id: str


def api_ids(records: Iterable[_HasApiId]) -> dict[str, str]:
    """Index records by source id, giving each one's ``api_id``."""
    return {record.id: record.api_id for record in records}


def map_circuit(source: SourceCircuit) -> CircuitRow:
    """Map a circuit."""
    return CircuitRow(
        id=derive_id(source.api_id),
        source_ref=source.api_id,
        reference=source.reference,
        name=source.name,
        locality=parse.optional_text(source.locality),
        country=parse.optional_text(source.country),
        country_code=parse.optional_text(source.country_code),
    )


def map_driver(source: SourceDriver) -> DriverRow:
    """Map a driver."""
    return DriverRow(
        id=derive_id(source.api_id),
        source_ref=source.api_id,
        reference=source.reference,
        forename=source.forename,
        surname=source.surname,
        abbreviation=parse.optional_text(source.abbreviation),
        nationality=parse.optional_text(source.nationality),
        permanent_number=parse.parse_optional_int(source.permanent_car_number),
        date_of_birth=parse.parse_optional_date(source.date_of_birth),
    )


def map_team(source: SourceTeam) -> TeamRow:
    """Map a team."""
    return TeamRow(
        id=derive_id(source.api_id),
        source_ref=source.api_id,
        reference=source.reference,
        name=source.name,
        nationality=parse.optional_text(source.nationality),
    )


def map_season(source: SourceSeason) -> SeasonRow:
    """Map a season."""
    return SeasonRow(id=derive_id(source.api_id), source_ref=source.api_id, year=int(source.year))


def resolve_round_numbers(rounds: Sequence[SourceRound]) -> dict[str, int]:
    """Give every round a number.

    A round without a number (a cancelled one) takes its place by date among
    the rounds of its season, ties broken by source id.
    """
    by_season: dict[str, list[SourceRound]] = defaultdict(list)
    for source in rounds:
        by_season[source.season_id].append(source)
    numbers: dict[str, int] = {}
    for season_rounds in by_season.values():
        ordered = sorted(season_rounds, key=lambda r: (r.date, int(r.id)))
        for rank, source in enumerate(ordered, start=1):
            numbers[source.id] = int(source.number) if source.number else rank
    return numbers


def map_round(source: SourceRound, *, seasons: ApiIds, circuits: ApiIds, number: int) -> RoundRow:
    """Map a round; ``number`` comes from ``resolve_round_numbers``."""
    return RoundRow(
        id=derive_id(source.api_id),
        source_ref=source.api_id,
        season_id=derive_id(seasons[source.season_id]),
        circuit_id=derive_id(circuits[source.circuit_id]),
        number=number,
        name=source.name,
        race_date=parse.parse_optional_date(source.date),
        is_cancelled=parse.parse_bool(source.is_cancelled),
    )


def map_session(source: SourceSession, *, rounds: ApiIds, status: SessionStatus) -> SessionRow:
    """Map a session, giving it the requested status.

    A session without a number (a cancelled one) is numbered zero.
    """
    return SessionRow(
        id=derive_id(source.api_id),
        source_ref=source.api_id,
        round_id=derive_id(rounds[source.round_id]),
        type=SessionType(source.type),
        number=parse.parse_optional_int(source.number) or _UNNUMBERED_SESSION,
        starts_at=parse.parse_optional_timestamp(source.timestamp),
        scheduled_laps=parse.parse_optional_int(source.scheduled_laps),
        status=status,
    )


def entry_parties(
    round_entries: Iterable[SourceRoundEntry],
    team_drivers: Iterable[SourceTeamDriver],
    *,
    drivers: ApiIds,
    teams: ApiIds,
) -> dict[str, EntryParties]:
    """Resolve each round entry to its driver, team and car number.

    A session entry reaches its driver and team only through its round entry
    and the round entry's team-driver contract.
    """
    contracts = {contract.id: contract for contract in team_drivers}
    parties: dict[str, EntryParties] = {}
    for entry in round_entries:
        contract = contracts[entry.team_driver_id]
        parties[entry.id] = EntryParties(
            driver_api_id=drivers[contract.driver_id],
            team_api_id=teams[contract.team_id],
            car_number=parse.parse_optional_int(entry.car_number),
        )
    return parties


def _entry_status(code: str) -> EntryStatus | None:
    if not code:
        return None
    try:
        return _ENTRY_STATUS_BY_CODE[code]
    except KeyError:
        raise ValueError(f"unknown entry status code {code}") from None


def _fastest_lap_rank(text: str) -> int | None:
    """Parse a rank; the source writes zero for an entry with no ranked lap."""
    return parse.parse_optional_int(text) or None


def map_session_entry(
    source: SourceSessionEntry,
    *,
    sessions: ApiIds,
    parties: Mapping[str, EntryParties],
    is_final: bool,
) -> SessionEntryRow:
    """Map a session entry with its classification as the dump holds it."""
    party = parties[source.round_entry_id]
    return SessionEntryRow(
        id=derive_id(source.api_id),
        source_ref=source.api_id,
        session_id=derive_id(sessions[source.session_id]),
        driver_id=derive_id(party.driver_api_id),
        team_id=derive_id(party.team_api_id),
        car_number=party.car_number,
        grid=parse.parse_optional_int(source.grid),
        position=parse.parse_optional_int(source.position),
        is_classified=parse.parse_optional_bool(source.is_classified),
        status=_entry_status(source.status),
        points=parse.parse_optional_decimal(source.points),
        time_ms=parse.parse_duration_ms(source.time),
        laps_completed=parse.parse_optional_int(source.laps_completed),
        fastest_lap_rank=_fastest_lap_rank(source.fastest_lap_rank),
        is_final=is_final,
    )


def map_lap(source: SourceLap, *, entries: ApiIds, number: int) -> LapRow:
    """Map a lap; ``number`` comes from ``LapNumbering`` when the dump has none."""
    return LapRow(
        id=derive_id(source.api_id),
        source_ref=source.api_id,
        session_entry_id=derive_id(entries[source.session_entry_id]),
        lap_number=number,
        position=parse.parse_optional_int(source.position),
        lap_time_ms=parse.parse_duration_ms(source.time),
        is_deleted=parse.parse_bool(source.is_deleted),
    )


def map_pit_stop(source: SourcePitStop, *, entries: ApiIds, lap_number: int | None) -> PitStopRow:
    """Map a pit stop; ``lap_number`` is the number of the lap it belongs to."""
    return PitStopRow(
        id=derive_id(source.api_id),
        source_ref=source.api_id,
        session_entry_id=derive_id(entries[source.session_entry_id]),
        lap_number=lap_number,
        stop_number=int(source.number),
        duration_ms=parse.parse_duration_ms(source.duration),
        local_time=parse.optional_text(source.local_timestamp),
    )


def session_places(
    sessions: Iterable[SourceSession],
    rounds: Iterable[SourceRound],
    *,
    round_ids: ApiIds,
    season_ids: ApiIds,
) -> dict[str, SessionPlace]:
    """Resolve each session to its round and season."""
    seasons_of_round = {r.id: r.season_id for r in rounds}
    return {
        session.id: SessionPlace(
            round_api_id=round_ids[session.round_id],
            season_api_id=season_ids[seasons_of_round[session.round_id]],
        )
        for session in sessions
    }


def standing_ref(table: str, session_api_id: str, entity_api_id: str) -> str:
    """Build the key of a championship row, which the dump gives no ``api_id``.

    A championship row is unique per session and driver (or team), so that
    pair is its natural key. Its operational id is derived from this key.
    """
    return f"{table}:{session_api_id}:{entity_api_id}"


def map_driver_standing(
    source: SourceDriverStanding,
    *,
    places: Mapping[str, SessionPlace],
    sessions: ApiIds,
    drivers: ApiIds,
) -> DriverStandingRow:
    """Map a driver's championship standing after a session."""
    ref = standing_ref("driverchampionship", sessions[source.session_id], drivers[source.driver_id])
    place = places[source.session_id]
    return DriverStandingRow(
        id=derive_id(ref),
        source_ref=ref,
        season_id=derive_id(place.season_api_id),
        round_id=derive_id(place.round_api_id),
        driver_id=derive_id(drivers[source.driver_id]),
        points=Decimal(source.points),
        position=parse.parse_optional_int(source.position),
        wins=int(source.win_count),
    )


def map_team_standing(
    source: SourceTeamStanding,
    *,
    places: Mapping[str, SessionPlace],
    sessions: ApiIds,
    teams: ApiIds,
) -> TeamStandingRow:
    """Map a team's championship standing after a session."""
    ref = standing_ref("teamchampionship", sessions[source.session_id], teams[source.team_id])
    place = places[source.session_id]
    return TeamStandingRow(
        id=derive_id(ref),
        source_ref=ref,
        season_id=derive_id(place.season_api_id),
        round_id=derive_id(place.round_api_id),
        team_id=derive_id(teams[source.team_id]),
        points=Decimal(source.points),
        position=parse.parse_optional_int(source.position),
        wins=int(source.win_count),
    )
