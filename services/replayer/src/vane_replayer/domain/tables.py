"""The operational tables the replayer writes, and their column allow-list.

Table and column names reach SQL only through this module's fixed lists, never
from data read from the dump.
"""

from collections.abc import Mapping
from enum import StrEnum


class Table(StrEnum):
    """Tables of the operational ``f1`` schema, in dependency order."""

    CIRCUITS = "circuits"
    DRIVERS = "drivers"
    TEAMS = "teams"
    SEASONS = "seasons"
    ROUNDS = "rounds"
    SESSIONS = "sessions"
    SESSION_ENTRIES = "session_entries"
    LAPS = "laps"
    PIT_STOPS = "pit_stops"
    REFERENCE_DRIVER_STANDINGS = "reference_driver_standings"
    REFERENCE_TEAM_STANDINGS = "reference_team_standings"
    STINTS = "stints"
    RACE_CONTROL_MESSAGES = "race_control_messages"
    WEATHER_SAMPLES = "weather_samples"


_KEY = ("id", "source_ref")

TABLE_COLUMNS: Mapping[Table, tuple[str, ...]] = {
    Table.CIRCUITS: (*_KEY, "reference", "name", "locality", "country", "country_code"),
    Table.DRIVERS: (
        *_KEY,
        "reference",
        "forename",
        "surname",
        "abbreviation",
        "nationality",
        "permanent_number",
        "date_of_birth",
    ),
    Table.TEAMS: (*_KEY, "reference", "name", "nationality"),
    Table.SEASONS: (*_KEY, "year"),
    Table.ROUNDS: (
        *_KEY,
        "season_id",
        "circuit_id",
        "number",
        "name",
        "race_date",
        "is_cancelled",
    ),
    Table.SESSIONS: (
        *_KEY,
        "round_id",
        "type",
        "number",
        "starts_at",
        "scheduled_laps",
        "status",
    ),
    Table.SESSION_ENTRIES: (
        *_KEY,
        "session_id",
        "driver_id",
        "team_id",
        "car_number",
        "grid",
        "position",
        "is_classified",
        "status",
        "points",
        "time_ms",
        "laps_completed",
        "fastest_lap_rank",
        "is_final",
    ),
    Table.LAPS: (*_KEY, "session_entry_id", "lap_number", "position", "lap_time_ms", "is_deleted"),
    Table.PIT_STOPS: (
        *_KEY,
        "session_entry_id",
        "lap_number",
        "stop_number",
        "duration_ms",
        "local_time",
    ),
    Table.REFERENCE_DRIVER_STANDINGS: (
        *_KEY,
        "season_id",
        "round_id",
        "driver_id",
        "points",
        "position",
        "wins",
    ),
    Table.REFERENCE_TEAM_STANDINGS: (
        *_KEY,
        "season_id",
        "round_id",
        "team_id",
        "points",
        "position",
        "wins",
    ),
    Table.STINTS: (
        *_KEY,
        "session_entry_id",
        "stint_number",
        "compound",
        "lap_start",
        "lap_end",
        "tyre_age_at_start",
    ),
    Table.RACE_CONTROL_MESSAGES: (
        *_KEY,
        "session_id",
        "recorded_at",
        "category",
        "message",
        "flag",
        "scope",
        "sector",
        "driver_number",
        "lap_number",
    ),
    Table.WEATHER_SAMPLES: (
        *_KEY,
        "session_id",
        "recorded_at",
        "air_temperature_c",
        "track_temperature_c",
        "humidity_pct",
        "pressure_mbar",
        "rainfall",
        "wind_direction_deg",
        "wind_speed_mps",
    ),
}


def updatable_columns(table: Table) -> tuple[str, ...]:
    """Return the columns an upsert may overwrite: all but the primary key."""
    return tuple(column for column in TABLE_COLUMNS[table] if column != "id")
