"""Records of the Jolpica CSV dump, as raw text.

Each record keeps only the columns the replayer uses, as the strings the dump
holds, with the empty string for a missing value. Conversion to typed values
is the mapping's job.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Self

type RawRow = Mapping[str, str]


class SourceTable(StrEnum):
    """The dump tables the replayer reads. The value is the table's file stem suffix."""

    CIRCUIT = "circuit"
    DRIVER = "driver"
    TEAM = "team"
    TEAM_DRIVER = "teamdriver"
    SEASON = "season"
    ROUND = "round"
    ROUND_ENTRY = "roundentry"
    SESSION = "session"
    SESSION_ENTRY = "sessionentry"
    LAP = "lap"
    PIT_STOP = "pitstop"
    DRIVER_CHAMPIONSHIP = "driverchampionship"
    TEAM_CHAMPIONSHIP = "teamchampionship"


@dataclass(frozen=True, slots=True)
class SourceCircuit:
    """A ``circuit`` row."""

    id: str
    api_id: str
    reference: str
    name: str
    locality: str
    country: str
    country_code: str

    @classmethod
    def from_row(cls, row: RawRow) -> Self:
        """Pick the used columns out of a CSV row."""
        return cls(
            id=row["id"],
            api_id=row["api_id"],
            reference=row["reference"],
            name=row["name"],
            locality=row["locality"],
            country=row["country"],
            country_code=row["country_code"],
        )


@dataclass(frozen=True, slots=True)
class SourceDriver:
    """A ``driver`` row."""

    id: str
    api_id: str
    reference: str
    forename: str
    surname: str
    abbreviation: str
    nationality: str
    permanent_car_number: str
    date_of_birth: str

    @classmethod
    def from_row(cls, row: RawRow) -> Self:
        """Pick the used columns out of a CSV row."""
        return cls(
            id=row["id"],
            api_id=row["api_id"],
            reference=row["reference"],
            forename=row["forename"],
            surname=row["surname"],
            abbreviation=row["abbreviation"],
            nationality=row["nationality"],
            permanent_car_number=row["permanent_car_number"],
            date_of_birth=row["date_of_birth"],
        )


@dataclass(frozen=True, slots=True)
class SourceTeam:
    """A ``team`` row."""

    id: str
    api_id: str
    reference: str
    name: str
    nationality: str

    @classmethod
    def from_row(cls, row: RawRow) -> Self:
        """Pick the used columns out of a CSV row."""
        return cls(
            id=row["id"],
            api_id=row["api_id"],
            reference=row["reference"],
            name=row["name"],
            nationality=row["nationality"],
        )


@dataclass(frozen=True, slots=True)
class SourceTeamDriver:
    """A ``teamdriver`` row: a driver contracted to a team for a season."""

    id: str
    driver_id: str
    team_id: str

    @classmethod
    def from_row(cls, row: RawRow) -> Self:
        """Pick the used columns out of a CSV row."""
        return cls(id=row["id"], driver_id=row["driver_id"], team_id=row["team_id"])


@dataclass(frozen=True, slots=True)
class SourceSeason:
    """A ``season`` row."""

    id: str
    api_id: str
    year: str

    @classmethod
    def from_row(cls, row: RawRow) -> Self:
        """Pick the used columns out of a CSV row."""
        return cls(id=row["id"], api_id=row["api_id"], year=row["year"])


@dataclass(frozen=True, slots=True)
class SourceRound:
    """A ``round`` row."""

    id: str
    api_id: str
    circuit_id: str
    season_id: str
    date: str
    is_cancelled: str
    name: str
    number: str

    @classmethod
    def from_row(cls, row: RawRow) -> Self:
        """Pick the used columns out of a CSV row."""
        return cls(
            id=row["id"],
            api_id=row["api_id"],
            circuit_id=row["circuit_id"],
            season_id=row["season_id"],
            date=row["date"],
            is_cancelled=row["is_cancelled"],
            name=row["name"],
            number=row["number"],
        )


@dataclass(frozen=True, slots=True)
class SourceRoundEntry:
    """A ``roundentry`` row: a driver and car taking part in a round."""

    id: str
    round_id: str
    team_driver_id: str
    car_number: str

    @classmethod
    def from_row(cls, row: RawRow) -> Self:
        """Pick the used columns out of a CSV row."""
        return cls(
            id=row["id"],
            round_id=row["round_id"],
            team_driver_id=row["team_driver_id"],
            car_number=row["car_number"],
        )


@dataclass(frozen=True, slots=True)
class SourceSession:
    """A ``session`` row."""

    id: str
    api_id: str
    round_id: str
    type: str
    number: str
    timestamp: str
    scheduled_laps: str
    is_cancelled: str

    @classmethod
    def from_row(cls, row: RawRow) -> Self:
        """Pick the used columns out of a CSV row."""
        return cls(
            id=row["id"],
            api_id=row["api_id"],
            round_id=row["round_id"],
            type=row["type"],
            number=row["number"],
            timestamp=row["timestamp"],
            scheduled_laps=row["scheduled_laps"],
            is_cancelled=row["is_cancelled"],
        )


@dataclass(frozen=True, slots=True)
class SourceSessionEntry:
    """A ``sessionentry`` row: one round entry's result in a session."""

    id: str
    api_id: str
    round_entry_id: str
    session_id: str
    grid: str
    position: str
    is_classified: str
    status: str
    points: str
    time: str
    laps_completed: str
    fastest_lap_rank: str

    @classmethod
    def from_row(cls, row: RawRow) -> Self:
        """Pick the used columns out of a CSV row."""
        return cls(
            id=row["id"],
            api_id=row["api_id"],
            round_entry_id=row["round_entry_id"],
            session_id=row["session_id"],
            grid=row["grid"],
            position=row["position"],
            is_classified=row["is_classified"],
            status=row["status"],
            points=row["points"],
            time=row["time"],
            laps_completed=row["laps_completed"],
            fastest_lap_rank=row["fastest_lap_rank"],
        )


@dataclass(frozen=True, slots=True)
class SourceLap:
    """A ``lap`` row."""

    id: str
    api_id: str
    session_entry_id: str
    number: str
    position: str
    time: str
    is_deleted: str

    @classmethod
    def from_row(cls, row: RawRow) -> Self:
        """Pick the used columns out of a CSV row."""
        return cls(
            id=row["id"],
            api_id=row["api_id"],
            session_entry_id=row["session_entry_id"],
            number=row["number"],
            position=row["position"],
            time=row["time"],
            is_deleted=row["is_deleted"],
        )


@dataclass(frozen=True, slots=True)
class SourcePitStop:
    """A ``pitstop`` row."""

    id: str
    api_id: str
    session_entry_id: str
    lap_id: str
    number: str
    duration: str
    local_timestamp: str

    @classmethod
    def from_row(cls, row: RawRow) -> Self:
        """Pick the used columns out of a CSV row."""
        return cls(
            id=row["id"],
            api_id=row["api_id"],
            session_entry_id=row["session_entry_id"],
            lap_id=row["lap_id"],
            number=row["number"],
            duration=row["duration"],
            local_timestamp=row["local_timestamp"],
        )


@dataclass(frozen=True, slots=True)
class SourceDriverStanding:
    """A ``driverchampionship`` row: a driver's standing after a session."""

    id: str
    driver_id: str
    session_id: str
    points: str
    position: str
    win_count: str

    @classmethod
    def from_row(cls, row: RawRow) -> Self:
        """Pick the used columns out of a CSV row."""
        return cls(
            id=row["id"],
            driver_id=row["driver_id"],
            session_id=row["session_id"],
            points=row["points"],
            position=row["position"],
            win_count=row["win_count"],
        )


@dataclass(frozen=True, slots=True)
class SourceTeamStanding:
    """A ``teamchampionship`` row: a team's standing after a session."""

    id: str
    team_id: str
    session_id: str
    points: str
    position: str
    win_count: str

    @classmethod
    def from_row(cls, row: RawRow) -> Self:
        """Pick the used columns out of a CSV row."""
        return cls(
            id=row["id"],
            team_id=row["team_id"],
            session_id=row["session_id"],
            points=row["points"],
            position=row["position"],
            win_count=row["win_count"],
        )
