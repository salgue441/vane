"""Lap features read from the Silver tables of the working database."""

from itertools import groupby
from pathlib import Path

import duckdb

from vane_runner.domain.anomaly import SessionLaps

_QUERY = """
with laps as (
    select
        sessions.id as session_id,
        seasons.year as season_year,
        rounds.number as round_number,
        sessions.type as session_type,
        sessions.starts_at,
        laps.session_entry_id,
        laps.lap_number,
        laps.lap_time_ms
    from silver.stg_laps as laps
    inner join silver.stg_session_entries as entries on laps.session_entry_id = entries.id
    inner join silver.stg_sessions as sessions on entries.session_id = sessions.id
    inner join silver.stg_rounds as rounds on sessions.round_id = rounds.id
    inner join silver.stg_seasons as seasons on rounds.season_id = seasons.id
    where
        sessions.type in ('R', 'SR')
        and not laps.is_deleted and not laps.is_lap_deleted
        and not entries.is_deleted and not sessions.is_deleted
        and laps.lap_number > 1 and laps.lap_time_ms > 0
),

recent as (
    select distinct session_id, season_year, round_number, starts_at
    from laps
    order by season_year desc, round_number desc, starts_at desc nulls last, session_id
    limit ?
)

select
    laps.session_id::varchar,
    laps.season_year,
    laps.round_number,
    laps.session_type,
    laps.lap_time_ms / median(laps.lap_time_ms) over (partition by laps.session_id),
    laps.lap_time_ms / median(laps.lap_time_ms) over (partition by laps.session_entry_id)
from laps
inner join recent on laps.session_id = recent.session_id
order by
    laps.season_year desc, laps.round_number desc, laps.starts_at desc nulls last,
    laps.session_id, laps.session_entry_id, laps.lap_number
"""


class DuckDbLapFeatures:
    """``LapFeatureReader`` over the working database of the last build."""

    def __init__(self, database: Path) -> None:
        """Read from ``database``, opened read-only for each call."""
        self._database = database

    def sessions(self, limit: int) -> list[SessionLaps]:
        """Return the most recent race sessions with their lap features."""
        with duckdb.connect(str(self._database), read_only=True) as connection:
            rows = connection.execute(_QUERY, [limit]).fetchall()
        return [
            SessionLaps(*key, features=tuple((row[4], row[5]) for row in group))
            for key, group in groupby(rows, key=lambda row: (row[0], row[1], row[2], row[3]))
        ]
