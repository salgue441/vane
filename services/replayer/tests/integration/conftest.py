from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
from psycopg import sql
from testcontainers.community.postgres import PostgresContainer

from vane_replayer.domain.tables import Table

SCHEMA = Path(__file__).parents[4] / "infra" / "postgres" / "001_schema.sql"
FIXTURE = Path(__file__).parents[1] / "fixtures" / "weekend"


@pytest.fixture(scope="session")
def postgres_dsn() -> Iterator[str]:
    if not SCHEMA.exists():
        pytest.skip(f"{SCHEMA} is not present in this checkout")
    container = PostgresContainer("postgres:17", driver=None)
    container.with_command("postgres -c fsync=off -c synchronous_commit=off")
    with container:
        dsn = container.get_connection_url()
        with psycopg.connect(dsn, autocommit=True) as connection:
            connection.execute(SCHEMA.read_text(encoding="utf-8"))
        yield dsn


@pytest.fixture
def connection(postgres_dsn: str) -> Iterator[psycopg.Connection]:
    with psycopg.connect(postgres_dsn, autocommit=True) as conn:
        tables = sql.SQL(", ").join(sql.Identifier("f1", table.value) for table in Table)
        conn.execute(sql.SQL("truncate {} cascade").format(tables))
        conn.execute("drop schema if exists f1_meta cascade")
        yield conn
