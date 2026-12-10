import psycopg
import pytest

from vane_replayer.adapters.postgres_progress import PostgresProgressStore
from vane_replayer.domain.progress import Progress

pytestmark = pytest.mark.integration


def test_nothing_is_saved_at_first(connection: psycopg.Connection) -> None:
    assert PostgresProgressStore(connection).load() is None


def test_the_last_saved_position_is_loaded(connection: psycopg.Connection) -> None:
    store = PostgresProgressStore(connection)

    store.save(Progress("session_a", 10, complete=False))
    store.save(Progress("session_a", 25, complete=True))

    assert store.load() == Progress("session_a", 25, complete=True)


def test_position_survives_a_new_store_on_the_same_database(connection: psycopg.Connection) -> None:
    PostgresProgressStore(connection).save(Progress("session_b", 3, complete=False))

    assert PostgresProgressStore(connection).load() == Progress("session_b", 3, complete=False)


def test_progress_lives_outside_the_replicated_schema(connection: psycopg.Connection) -> None:
    PostgresProgressStore(connection).save(Progress("s", 1, complete=False))

    tables = connection.execute(
        "select table_schema from information_schema.tables where table_name = 'replay_progress'"
    ).fetchall()
    assert tables == [("f1_meta",)]
