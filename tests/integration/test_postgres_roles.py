"""The Debezium role can read and replicate the operational schema, and nothing else."""

import psycopg
import pytest

from tests.integration.conftest import Stack

pytestmark = pytest.mark.integration


@pytest.fixture
def debezium(stack: Stack) -> psycopg.Connection[tuple[object, ...]]:
    dsn = stack.pg_dsn.replace(
        f"{stack.env['VANE_PG_USER']}:{stack.env['VANE_PG_PASSWORD']}",
        f"debezium:{stack.env['VANE_DEBEZIUM_PASSWORD']}",
    )
    return psycopg.connect(dsn, autocommit=True)


def test_debezium_role_is_replication_only_not_superuser(
    debezium: psycopg.Connection[tuple[object, ...]],
) -> None:
    row = debezium.execute(
        "select rolsuper, rolreplication, rolcreatedb, rolcreaterole from pg_roles"
        " where rolname = current_user"
    ).fetchone()
    assert row == (False, True, False, False)


def test_debezium_role_can_read_but_not_write(
    debezium: psycopg.Connection[tuple[object, ...]],
) -> None:
    assert debezium.execute("select count(*) from f1.circuits").fetchone() is not None
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        debezium.execute("delete from f1.circuits")


def test_publication_covers_every_f1_table(stack: Stack) -> None:
    with psycopg.connect(stack.pg_dsn) as conn:
        tables = conn.execute(
            "select count(*) from pg_publication_tables where pubname = 'vane_f1'"
        ).fetchone()
        expected = conn.execute(
            "select count(*) from information_schema.tables where table_schema = 'f1'"
            " and table_type = 'BASE TABLE'"
        ).fetchone()
    assert tables == expected == (11,)
