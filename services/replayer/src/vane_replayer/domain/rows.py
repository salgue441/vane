"""Typed rows of the operational schema.

Rows are frozen dataclasses. They carry only the columns the replayer writes;
``created_at`` and ``updated_at`` are maintained by the database.
"""

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import ClassVar
from uuid import UUID

from vane_replayer.domain.tables import Table


class SessionType(StrEnum):
    """The session types of the source."""

    R = "R"
    SR = "SR"
    Q1 = "Q1"
    Q2 = "Q2"
    Q3 = "Q3"
    QB = "QB"
    QA = "QA"
    QO = "QO"
    SQ1 = "SQ1"
    SQ2 = "SQ2"
    SQ3 = "SQ3"
    FP1 = "FP1"
    FP2 = "FP2"
    FP3 = "FP3"


class SessionStatus(StrEnum):
    """Lifecycle of a session; it only ever moves forward."""

    SCHEDULED = "scheduled"
    LIVE = "live"
    FINISHED = "finished"


class EntryStatus(StrEnum):
    """How a session entry ended."""

    FINISHED = "finished"
    LAPPED = "lapped"
    ACCIDENT = "accident"
    RETIRED = "retired"
    DISQUALIFIED = "disqualified"
    DID_NOT_START = "did_not_start"
    DID_NOT_QUALIFY = "did_not_qualify"
    DID_NOT_PREQUALIFY = "did_not_prequalify"


@dataclass(frozen=True, slots=True)
class CircuitRow:
    """A row of ``f1.circuits``."""

    table: ClassVar[Table] = Table.CIRCUITS
    id: UUID
    source_ref: str
    reference: str
    name: str
    locality: str | None
    country: str | None
    country_code: str | None


@dataclass(frozen=True, slots=True)
class DriverRow:
    """A row of ``f1.drivers``."""

    table: ClassVar[Table] = Table.DRIVERS
    id: UUID
    source_ref: str
    reference: str
    forename: str
    surname: str
    abbreviation: str | None
    nationality: str | None
    permanent_number: int | None
    date_of_birth: date | None


@dataclass(frozen=True, slots=True)
class TeamRow:
    """A row of ``f1.teams``."""

    table: ClassVar[Table] = Table.TEAMS
    id: UUID
    source_ref: str
    reference: str
    name: str
    nationality: str | None


@dataclass(frozen=True, slots=True)
class SeasonRow:
    """A row of ``f1.seasons``."""

    table: ClassVar[Table] = Table.SEASONS
    id: UUID
    source_ref: str
    year: int


@dataclass(frozen=True, slots=True)
class RoundRow:
    """A row of ``f1.rounds``."""

    table: ClassVar[Table] = Table.ROUNDS
    id: UUID
    source_ref: str
    season_id: UUID
    circuit_id: UUID
    number: int
    name: str
    race_date: date | None
    is_cancelled: bool


@dataclass(frozen=True, slots=True)
class SessionRow:
    """A row of ``f1.sessions``."""

    table: ClassVar[Table] = Table.SESSIONS
    id: UUID
    source_ref: str
    round_id: UUID
    type: SessionType
    number: int
    starts_at: datetime | None
    scheduled_laps: int | None
    status: SessionStatus


@dataclass(frozen=True, slots=True)
class SessionEntryRow:
    """A row of ``f1.session_entries``."""

    table: ClassVar[Table] = Table.SESSION_ENTRIES
    id: UUID
    source_ref: str
    session_id: UUID
    driver_id: UUID
    team_id: UUID
    car_number: int | None
    grid: int | None
    position: int | None
    is_classified: bool | None
    status: EntryStatus | None
    points: Decimal | None
    time_ms: int | None
    laps_completed: int | None
    fastest_lap_rank: int | None
    is_final: bool


@dataclass(frozen=True, slots=True)
class LapRow:
    """A row of ``f1.laps``."""

    table: ClassVar[Table] = Table.LAPS
    id: UUID
    source_ref: str
    session_entry_id: UUID
    lap_number: int
    position: int | None
    lap_time_ms: int | None
    is_deleted: bool


@dataclass(frozen=True, slots=True)
class PitStopRow:
    """A row of ``f1.pit_stops``."""

    table: ClassVar[Table] = Table.PIT_STOPS
    id: UUID
    source_ref: str
    session_entry_id: UUID
    lap_number: int | None
    stop_number: int
    duration_ms: int | None
    local_time: str | None


@dataclass(frozen=True, slots=True)
class DriverStandingRow:
    """A row of ``f1.reference_driver_standings``."""

    table: ClassVar[Table] = Table.REFERENCE_DRIVER_STANDINGS
    id: UUID
    source_ref: str
    season_id: UUID
    round_id: UUID
    driver_id: UUID
    points: Decimal
    position: int | None
    wins: int


@dataclass(frozen=True, slots=True)
class TeamStandingRow:
    """A row of ``f1.reference_team_standings``."""

    table: ClassVar[Table] = Table.REFERENCE_TEAM_STANDINGS
    id: UUID
    source_ref: str
    season_id: UUID
    round_id: UUID
    team_id: UUID
    points: Decimal
    position: int | None
    wins: int


@dataclass(frozen=True, slots=True)
class StintRow:
    """A row of ``f1.stints``. The compound is the source's own word."""

    table: ClassVar[Table] = Table.STINTS
    id: UUID
    source_ref: str
    session_entry_id: UUID
    stint_number: int
    compound: str | None
    lap_start: int
    lap_end: int | None
    tyre_age_at_start: int | None


@dataclass(frozen=True, slots=True)
class RaceControlRow:
    """A row of ``f1.race_control_messages``."""

    table: ClassVar[Table] = Table.RACE_CONTROL_MESSAGES
    id: UUID
    source_ref: str
    session_id: UUID
    recorded_at: datetime
    category: str
    message: str
    flag: str | None
    scope: str | None
    sector: int | None
    driver_number: int | None
    lap_number: int | None


@dataclass(frozen=True, slots=True)
class WeatherRow:
    """A row of ``f1.weather_samples``."""

    table: ClassVar[Table] = Table.WEATHER_SAMPLES
    id: UUID
    source_ref: str
    session_id: UUID
    recorded_at: datetime
    air_temperature_c: Decimal | None
    track_temperature_c: Decimal | None
    humidity_pct: Decimal | None
    pressure_mbar: Decimal | None
    rainfall: bool
    wind_direction_deg: int | None
    wind_speed_mps: Decimal | None


type Row = (
    CircuitRow
    | DriverRow
    | TeamRow
    | SeasonRow
    | RoundRow
    | SessionRow
    | SessionEntryRow
    | LapRow
    | PitStopRow
    | DriverStandingRow
    | TeamStandingRow
    | StintRow
    | RaceControlRow
    | WeatherRow
)

ROW_TYPES: dict[Table, type[Row]] = {
    Table.CIRCUITS: CircuitRow,
    Table.DRIVERS: DriverRow,
    Table.TEAMS: TeamRow,
    Table.SEASONS: SeasonRow,
    Table.ROUNDS: RoundRow,
    Table.SESSIONS: SessionRow,
    Table.SESSION_ENTRIES: SessionEntryRow,
    Table.LAPS: LapRow,
    Table.PIT_STOPS: PitStopRow,
    Table.REFERENCE_DRIVER_STANDINGS: DriverStandingRow,
    Table.REFERENCE_TEAM_STANDINGS: TeamStandingRow,
    Table.STINTS: StintRow,
    Table.RACE_CONTROL_MESSAGES: RaceControlRow,
    Table.WEATHER_SAMPLES: WeatherRow,
}
