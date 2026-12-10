from dataclasses import replace
from decimal import Decimal

import psycopg
import pytest

from vane_replayer.adapters.postgres_store import PostgresStore
from vane_replayer.domain.ids import derive_id
from vane_replayer.domain.rows import (
    CircuitRow,
    DriverRow,
    RoundRow,
    SeasonRow,
    SessionEntryRow,
    SessionRow,
    SessionStatus,
    SessionType,
    TeamRow,
)
from vane_replayer.domain.tables import TABLE_COLUMNS, Table
from vane_replayer.testing import make_entry

pytestmark = pytest.mark.integration


def circuit(name: str = "Shanghai", ref: str = "circuit_a") -> CircuitRow:
    return CircuitRow(
        id=derive_id(ref),
        source_ref=ref,
        reference="shanghai",
        name=name,
        locality=None,
        country="China",
        country_code="CHN",
    )


def seed_session(store: PostgresStore, status: SessionStatus) -> SessionRow:
    store.upsert(Table.CIRCUITS, [circuit()])
    season = SeasonRow(id=derive_id("s"), source_ref="s", year=2024)
    store.upsert(Table.SEASONS, [season])
    round_row = RoundRow(
        id=derive_id("r"),
        source_ref="r",
        season_id=season.id,
        circuit_id=circuit().id,
        number=5,
        name="Chinese Grand Prix",
        race_date=None,
        is_cancelled=False,
    )
    store.upsert(Table.ROUNDS, [round_row])
    session = SessionRow(
        id=derive_id("session"),
        source_ref="session",
        round_id=round_row.id,
        type=SessionType.R,
        number=1,
        starts_at=None,
        scheduled_laps=None,
        status=status,
    )
    store.upsert(Table.SESSIONS, [session])
    return session


def status_of(connection: psycopg.Connection, session: SessionRow) -> str:
    row = connection.execute(
        "select status from f1.sessions where id = %s", (session.id,)
    ).fetchone()
    assert row is not None
    return str(row[0])


def test_every_allow_listed_column_exists_and_required_columns_are_covered(
    connection: psycopg.Connection,
) -> None:
    for table, columns in TABLE_COLUMNS.items():
        found = connection.execute(
            "select column_name, is_nullable, column_default from information_schema.columns "
            "where table_schema = 'f1' and table_name = %s",
            (table.value,),
        ).fetchall()
        in_db = {name for name, _, _ in found}
        required = {
            name for name, nullable, default in found if nullable == "NO" and default is None
        }
        assert set(columns) <= in_db, table
        assert required <= set(columns), table


@pytest.mark.parametrize("count", [1, 5, 500])
def test_upsert_inserts_then_overwrites_by_id(connection: psycopg.Connection, count: int) -> None:
    store = PostgresStore(connection)
    rows = [circuit(ref=f"c{i}") for i in range(count)]
    store.upsert(Table.CIRCUITS, rows)

    store.upsert(Table.CIRCUITS, [replace(row, name="Renamed") for row in rows])

    names = connection.execute("select distinct name from f1.circuits").fetchall()
    assert names == [("Renamed",)]
    assert connection.execute("select count(*) from f1.circuits").fetchone() == (count,)


def test_unchanged_rows_are_not_touched(connection: psycopg.Connection) -> None:
    store = PostgresStore(connection)
    store.upsert(Table.CIRCUITS, [circuit()])
    before = connection.execute("select xmin::text, updated_at from f1.circuits").fetchone()

    store.upsert(Table.CIRCUITS, [circuit()])

    assert connection.execute("select xmin::text, updated_at from f1.circuits").fetchone() == before


def test_upsert_of_nothing_is_allowed(connection: psycopg.Connection) -> None:
    PostgresStore(connection).upsert(Table.CIRCUITS, [])

    assert connection.execute("select count(*) from f1.circuits").fetchone() == (0,)


def test_session_status_never_moves_backwards(connection: psycopg.Connection) -> None:
    store = PostgresStore(connection)
    session = seed_session(store, SessionStatus.FINISHED)

    store.upsert(Table.SESSIONS, [replace(session, status=SessionStatus.SCHEDULED)])
    store.update(Table.SESSIONS, session.id, {"status": SessionStatus.LIVE})

    assert status_of(connection, session) == "finished"


def test_session_status_moves_forward(connection: psycopg.Connection) -> None:
    store = PostgresStore(connection)
    session = seed_session(store, SessionStatus.SCHEDULED)

    store.update(Table.SESSIONS, session.id, {"status": SessionStatus.LIVE})
    assert status_of(connection, session) == "live"
    store.update(Table.SESSIONS, session.id, {"status": SessionStatus.FINISHED})

    assert status_of(connection, session) == "finished"


def seed_entry(store: PostgresStore, session: SessionRow) -> SessionEntryRow:
    entry = make_entry("entry", session, grid=1, position=1)
    store.upsert(
        Table.DRIVERS,
        [
            DriverRow(
                id=entry.driver_id,
                source_ref="d",
                reference="d",
                forename="A",
                surname="B",
                abbreviation=None,
                nationality=None,
                permanent_number=None,
                date_of_birth=None,
            )
        ],
    )
    store.upsert(
        Table.TEAMS,
        [TeamRow(id=entry.team_id, source_ref="t", reference="t", name="T", nationality=None)],
    )
    store.upsert(Table.SESSION_ENTRIES, [entry])
    return entry


def test_final_entry_is_not_reverted_to_an_unclassified_one(
    connection: psycopg.Connection,
) -> None:
    store = PostgresStore(connection)
    entry = seed_entry(store, seed_session(store, SessionStatus.FINISHED))
    unclassified = replace(
        entry,
        position=None,
        points=None,
        status=None,
        is_classified=None,
        time_ms=None,
        laps_completed=None,
        fastest_lap_rank=None,
        is_final=False,
    )

    store.upsert(Table.SESSION_ENTRIES, [unclassified])

    row = connection.execute(
        "select position, points, is_final from f1.session_entries where id = %s", (entry.id,)
    ).fetchone()
    assert row == (1, Decimal("25.00"), True)


def test_update_changes_only_the_given_columns(connection: psycopg.Connection) -> None:
    store = PostgresStore(connection)
    entry = seed_entry(store, seed_session(store, SessionStatus.LIVE))

    store.update(Table.SESSION_ENTRIES, entry.id, {"position": 7, "status": "retired"})

    row = connection.execute(
        "select position, status, grid from f1.session_entries where id = %s", (entry.id,)
    ).fetchone()
    assert row == (7, "retired", 1)


def test_update_of_a_missing_row_is_an_error(connection: psycopg.Connection) -> None:
    with pytest.raises(LookupError, match="no row"):
        PostgresStore(connection).update(Table.CIRCUITS, derive_id("none"), {"name": "x"})


@pytest.mark.parametrize("column", ["id", "source_ref", "nope", "name; drop table f1.circuits"])
def test_update_rejects_columns_outside_the_allow_list(
    connection: psycopg.Connection, column: str
) -> None:
    store = PostgresStore(connection)
    store.upsert(Table.CIRCUITS, [circuit()])

    with pytest.raises(ValueError, match="column"):
        store.update(Table.CIRCUITS, circuit().id, {column: "x"})
