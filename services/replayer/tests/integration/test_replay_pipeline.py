from collections.abc import Mapping, Sequence
from contextlib import AbstractContextManager
from pathlib import Path
from uuid import UUID

import psycopg
import pytest
from psycopg import sql

from vane_config.domain.store import SettingsStore
from vane_config.testing import StubSource
from vane_replayer.adapters.csv_dump import CsvDumpReader
from vane_replayer.adapters.openf1_cache import FileRecordingCache
from vane_replayer.adapters.postgres_progress import PostgresProgressStore
from vane_replayer.adapters.postgres_store import PostgresStore
from vane_replayer.app.backfill import Backfill
from vane_replayer.app.catalog import Catalog
from vane_replayer.app.fetch_telemetry import fetch_telemetry
from vane_replayer.app.live import LiveReplay
from vane_replayer.app.recordings import load_recordings
from vane_replayer.domain.events import Scalar
from vane_replayer.domain.rows import Row, SessionRow
from vane_replayer.domain.settings import ReplayerSettings
from vane_replayer.domain.tables import Table
from vane_replayer.testing import (
    FakePublisher,
    RecordingSleeper,
    ReplayInterrupted,
    StepClock,
    SyntheticOpenF1,
)

pytestmark = pytest.mark.integration

FIXTURE = Path(__file__).parents[1] / "fixtures" / "weekend"
EXPECTED = {
    Table.CIRCUITS: 1,
    Table.DRIVERS: 21,
    Table.TEAMS: 10,
    Table.SEASONS: 1,
    Table.ROUNDS: 1,
    Table.SESSIONS: 9,
    Table.SESSION_ENTRIES: 130,
    Table.LAPS: 1886,
    Table.PIT_STOPS: 41,
    Table.REFERENCE_DRIVER_STANDINGS: 21,
    Table.REFERENCE_TEAM_STANDINGS: 10,
    # Filled only by OpenF1 recordings.
    Table.STINTS: 0,
    Table.RACE_CONTROL_MESSAGES: 0,
    Table.WEATHER_SAMPLES: 0,
}


class SpyStore:
    """Writes through to Postgres and remembers the order of session statuses."""

    def __init__(self, inner: PostgresStore) -> None:
        self._inner = inner
        self.statuses: dict[UUID, list[str]] = {}

    def transaction(self) -> AbstractContextManager[object]:
        return self._inner.transaction()

    def set_drift(self, target: Table | None) -> None:
        self._inner.set_drift(target)

    def upsert(self, table: Table, rows: Sequence[Row]) -> None:
        for row in rows:
            if isinstance(row, SessionRow):
                self.statuses.setdefault(row.id, []).append(row.status)
        self._inner.upsert(table, rows)

    def update(self, table: Table, row_id: UUID, changes: Mapping[str, Scalar]) -> None:
        if table is Table.SESSIONS and "status" in changes:
            self.statuses.setdefault(row_id, []).append(str(changes["status"]))
        self._inner.update(table, row_id, changes)


def settings(live_season: int) -> SettingsStore[ReplayerSettings]:
    return SettingsStore(ReplayerSettings, StubSource({"live_season": live_season}))


def backfill(connection: psycopg.Connection, live_season: int = 2025) -> None:
    Backfill(
        CsvDumpReader(FIXTURE), PostgresStore(connection), settings(live_season), StepClock()
    ).run()


def live(
    connection: psycopg.Connection,
    store: SpyStore | None = None,
    sleeper: RecordingSleeper | None = None,
) -> None:
    LiveReplay(
        reader=CsvDumpReader(FIXTURE),
        store=store or PostgresStore(connection),
        progress=PostgresProgressStore(connection),
        settings=settings(2024),
        sleeper=sleeper or RecordingSleeper(),
        clock=StepClock(),
    ).run()


def counts(connection: psycopg.Connection) -> dict[Table, int]:
    result: dict[Table, int] = {}
    for table in Table:
        query = sql.SQL("select count(*) from {}.{}").format(
            sql.Identifier("f1"), sql.Identifier(table.value)
        )
        row = connection.execute(query).fetchone()
        assert row is not None
        result[table] = row[0]
    return result


def snapshot(connection: psycopg.Connection) -> dict[Table, list[tuple[object, ...]]]:
    """Every row of every table, without the bookkeeping timestamps."""
    result: dict[Table, list[tuple[object, ...]]] = {}
    for table in Table:
        columns = connection.execute(
            "select column_name from information_schema.columns where table_schema = 'f1' "
            "and table_name = %s and column_name not in ('created_at', 'updated_at') "
            "order by column_name",
            (table.value,),
        ).fetchall()
        query = sql.SQL("select {} from {}.{} order by id").format(
            sql.SQL(", ").join(sql.Identifier(name) for (name,) in columns),
            sql.Identifier("f1"),
            sql.Identifier(table.value),
        )
        result[table] = connection.execute(query).fetchall()
    return result


def touch_marks(connection: psycopg.Connection) -> dict[Table, list[tuple[object, ...]]]:
    marks: dict[Table, list[tuple[object, ...]]] = {}
    for table in Table:
        query = sql.SQL("select id, updated_at from {}.{} order by id").format(
            sql.Identifier("f1"), sql.Identifier(table.value)
        )
        marks[table] = connection.execute(query).fetchall()
    return marks


def test_backfill_loads_the_final_state(connection: psycopg.Connection) -> None:
    backfill(connection)

    assert counts(connection) == EXPECTED
    assert connection.execute("select distinct status from f1.sessions").fetchall() == [
        ("finished",)
    ]
    assert connection.execute("select distinct is_final from f1.session_entries").fetchall() == [
        (True,)
    ]


def test_live_season_is_left_to_the_live_replay(connection: psycopg.Connection) -> None:
    backfill(connection, live_season=2024)

    assert counts(connection)[Table.SESSIONS] == 0
    assert counts(connection)[Table.DRIVERS] == 21


def test_live_replay_produces_the_expected_rows_and_transitions(
    connection: psycopg.Connection,
) -> None:
    spy = SpyStore(PostgresStore(connection))

    live(connection, spy)

    assert counts(connection) == EXPECTED
    assert len(spy.statuses) == 9
    assert all(history == ["scheduled", "live", "finished"] for history in spy.statuses.values())
    assert connection.execute("select distinct is_final from f1.session_entries").fetchall() == [
        (True,)
    ]
    assert connection.execute(
        "select count(*) from f1.session_entries where position is not null and status is null "
        "and session_id in (select id from f1.sessions where type = 'R')"
    ).fetchone() == (0,)


def test_live_replay_and_backfill_end_in_the_same_state(connection: psycopg.Connection) -> None:
    live(connection)
    replayed = snapshot(connection)
    for table in reversed(list(Table)):
        connection.execute(
            sql.SQL("truncate {}.{} cascade").format(
                sql.Identifier("f1"), sql.Identifier(table.value)
            )
        )

    backfill(connection)

    assert snapshot(connection) == replayed


def test_rerunning_a_finished_replay_changes_nothing(connection: psycopg.Connection) -> None:
    live(connection)
    before = touch_marks(connection)

    live(connection)

    assert touch_marks(connection) == before


def test_rerunning_a_backfill_changes_nothing(connection: psycopg.Connection) -> None:
    backfill(connection)
    before = touch_marks(connection)

    backfill(connection)

    assert touch_marks(connection) == before


def test_replaying_again_from_the_start_never_rewinds_state(connection: psycopg.Connection) -> None:
    live(connection)
    final = snapshot(connection)
    connection.execute("delete from f1_meta.replay_progress")

    live(connection)

    assert snapshot(connection) == final


def test_restart_mid_season_resumes_without_duplicating_rows(
    connection: psycopg.Connection,
) -> None:
    with pytest.raises(ReplayInterrupted):
        live(connection, sleeper=RecordingSleeper(crash_after=700))
    partial = counts(connection)
    assert 0 < partial[Table.LAPS] < EXPECTED[Table.LAPS]

    live(connection)

    assert counts(connection) == EXPECTED


def test_a_recording_fills_the_openf1_tables_and_closes_its_stints(
    connection: psycopg.Connection, tmp_path: Path
) -> None:
    cache = FileRecordingCache(tmp_path)
    catalog = Catalog(CsvDumpReader(FIXTURE))
    fetch_telemetry(SyntheticOpenF1(), cache, catalog, season=2024, rounds=(5,))
    publisher = FakePublisher()

    LiveReplay(
        reader=CsvDumpReader(FIXTURE),
        store=PostgresStore(connection),
        progress=PostgresProgressStore(connection),
        settings=settings(2024),
        sleeper=RecordingSleeper(),
        clock=StepClock(),
        recordings=load_recordings(cache),
        publisher=publisher,
    ).run()

    assert counts(connection) == EXPECTED | {
        Table.STINTS: 3,
        Table.RACE_CONTROL_MESSAGES: 5,
        Table.WEATHER_SAMPLES: 3,
    }
    open_stints = connection.execute("select count(*) from f1.stints where lap_end is null")
    assert open_stints.fetchone() == (0,)
    assert len(publisher.sent) == 80
