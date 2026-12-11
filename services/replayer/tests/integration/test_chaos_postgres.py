"""Chaos against the real schema: every faulty value must get through to the log."""

from pathlib import Path
from typing import Any

import psycopg
import pytest

from vane_config.domain.store import SettingsStore
from vane_config.testing import StubSource
from vane_replayer.adapters.csv_dump import CsvDumpReader
from vane_replayer.adapters.postgres_progress import PostgresProgressStore
from vane_replayer.adapters.postgres_store import PostgresStore
from vane_replayer.app.live import LiveReplay, LiveReport
from vane_replayer.domain.chaos import DRIFT_COLUMN, UNKNOWN_STATUS
from vane_replayer.domain.settings import ReplayerSettings
from vane_replayer.domain.tables import Table
from vane_replayer.testing import RecordingSleeper, StepClock

pytestmark = pytest.mark.integration

FIXTURE = Path(__file__).parents[1] / "fixtures" / "weekend"
CHAOS: dict[str, Any] = {
    "seed": 5,
    "non_positive_lap_time_rate": 0.05,
    "null_reference_rate": 0.2,
    "unknown_status_rate": 0.2,
    "lap_number_rate": 0.05,
    "schema_drift": {"rate": 1, "table": "pit_stops"},
}


def replay(connection: psycopg.Connection) -> LiveReport:
    settings = SettingsStore(ReplayerSettings, StubSource({"live_season": 2024, "chaos": CHAOS}))
    return LiveReplay(
        reader=CsvDumpReader(FIXTURE),
        store=PostgresStore(connection),
        progress=PostgresProgressStore(connection),
        settings=settings,
        sleeper=RecordingSleeper(),
        clock=StepClock(),
    ).run()


def count(connection: psycopg.Connection, query: str) -> int:
    row = connection.execute(query).fetchone()
    assert row is not None
    return int(row[0])


def columns_of(connection: psycopg.Connection, table: str) -> set[str]:
    rows = connection.execute(
        "select column_name from information_schema.columns "
        "where table_schema = 'f1' and table_name = %s",
        (table,),
    ).fetchall()
    return {str(row[0]) for row in rows}


def test_every_row_fault_is_accepted_by_the_operational_schema(
    connection: psycopg.Connection,
) -> None:
    report = replay(connection)

    assert len(report.faults) == 4
    assert count(connection, "select count(*) from f1.laps where lap_time_ms <= 0") > 0
    assert (
        count(
            connection,
            "select count(*) from f1.session_entries where driver_id is null or session_id is null",
        )
        > 0
    )
    unknown = connection.execute(
        "select count(*) from f1.session_entries where status = %s", (UNKNOWN_STATUS,)
    ).fetchone()
    assert unknown is not None
    assert unknown[0] > 0
    assert (
        count(
            connection,
            "select count(*) from (select 1 from f1.laps "
            "group by session_entry_id, lap_number having count(*) > 1) d",
        )
        > 0
    )
    assert DRIFT_COLUMN not in columns_of(connection, "pit_stops")


def test_replaying_twice_with_chaos_leaves_the_database_as_it_was(
    connection: psycopg.Connection,
) -> None:
    replay(connection)
    laps = count(connection, "select count(*) from f1.laps")
    connection.execute("drop schema f1_meta cascade")
    touched = connection.execute("select max(updated_at) from f1.laps").fetchone()

    replay(connection)

    assert count(connection, "select count(*) from f1.laps") == laps
    assert connection.execute("select max(updated_at) from f1.laps").fetchone() == touched


def test_the_drift_column_moves_between_tables_and_goes_away(
    connection: psycopg.Connection,
) -> None:
    store = PostgresStore(connection)

    store.set_drift(Table.LAPS)
    store.set_drift(Table.LAPS)
    assert DRIFT_COLUMN in columns_of(connection, "laps")
    store.set_drift(Table.PIT_STOPS)
    assert DRIFT_COLUMN not in columns_of(connection, "laps")
    assert DRIFT_COLUMN in columns_of(connection, "pit_stops")
    store.set_drift(None)
    assert DRIFT_COLUMN not in columns_of(connection, "pit_stops")
