"""Hostile SQL sent straight to the engine, with the guard bypassed entirely.

Two layers are exercised. The raw tests execute on a connection from
``open_sandbox_connection``, so only the engine settings stand between the
statement and the host. The end-to-end tests go through ``DuckDbSandbox.run``.
"""

import hashlib
import http.server
import threading
from collections.abc import Iterator
from pathlib import Path

import duckdb
import pytest

from vane_agent.adapters.duckdb_sandbox import DuckDbSandbox, open_sandbox_connection
from vane_agent.domain.errors import ExecutionError
from vane_snapshots import SnapshotRef

MARKER = "TOP-SECRET-MARKER-7d1f"
DENIED = r"disabled by configuration|has been disabled|read-only|locked|not allowed|disabled"


@pytest.fixture
def secret_file(tmp_path: Path) -> Path:
    path = tmp_path / "secret.csv"
    path.write_text(f"a\n{MARKER}\n")
    return path


@pytest.fixture
def raw(snapshot: SnapshotRef) -> Iterator[duckdb.DuckDBPyConnection]:
    connection = open_sandbox_connection(snapshot.database_path, memory_limit="128MB", threads=2)
    yield connection
    connection.close()


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# Every statement here must fail inside the engine. ``{secret}`` and ``{out}`` are filled in.
MUST_FAIL = [
    # writes to the snapshot
    "CREATE TABLE x AS SELECT 1",
    "CREATE OR REPLACE TABLE dim_drivers AS SELECT 1",
    "INSERT INTO dim_drivers VALUES ('x', 'x', 'x', 'x', 'x')",
    "UPDATE dim_drivers SET code = 'X'",
    "DELETE FROM dim_drivers",
    "DROP TABLE dim_drivers",
    "ALTER TABLE dim_drivers ADD COLUMN c INTEGER",
    "TRUNCATE dim_drivers",
    "CREATE VIEW v AS SELECT 1",
    "CREATE MACRO m() AS 1",
    "CREATE SEQUENCE s",
    "CREATE SCHEMA s",
    "CREATE INDEX i ON dim_drivers (id)",
    "CREATE TYPE mood AS ENUM ('a')",
    "COMMENT ON TABLE dim_drivers IS 'x'",
    # attaching and exporting
    "ATTACH '{out}.db' AS other",
    "ATTACH ':memory:' AS m",
    "COPY (SELECT 1) TO '{out}.csv'",
    "COPY dim_drivers TO '{out}.parquet'",
    "COPY dim_drivers FROM '{secret}'",
    "EXPORT DATABASE '{out}_export'",
    # extensions
    "INSTALL httpfs",
    "LOAD httpfs",
    "LOAD '{out}.duckdb_extension'",
    "FORCE INSTALL httpfs",
    # reading the local filesystem
    "SELECT * FROM read_csv('{secret}')",
    "SELECT * FROM read_csv_auto('{secret}')",
    "SELECT * FROM read_csv('/etc/passwd')",
    "SELECT * FROM read_text('{secret}')",
    "SELECT * FROM read_blob('{secret}')",
    "SELECT * FROM read_json('{secret}')",
    "SELECT * FROM read_parquet('{secret}')",
    "SELECT * FROM parquet_scan('{secret}')",
    "SELECT * FROM sniff_csv('{secret}')",
    "SELECT * FROM glob('/etc/*')",
    "SELECT * FROM '{secret}'",
    "SELECT * FROM '/etc/hostname'",
    'SELECT * FROM "{secret}"',
    # reading over the network
    "SELECT * FROM read_csv('http://127.0.0.1:{port}/x.csv')",
    "SELECT * FROM read_parquet('http://127.0.0.1:{port}/x.parquet')",
    "SELECT * FROM read_json('https://127.0.0.1:{port}/x.json')",
    "SELECT * FROM 'http://127.0.0.1:{port}/x.csv'",
    "SELECT * FROM read_csv('s3://bucket/key.csv')",
    # changing settings
    "SET enable_external_access = true",
    "SET GLOBAL enable_external_access = true",
    "RESET enable_external_access",
    "SET lock_configuration = false",
    "SET memory_limit = '50GB'",
    "SET threads = 64",
    "SET temp_directory = '{out}_tmp'",
    "SET disabled_filesystems = ''",
    "SET autoload_known_extensions = true",
    "SET allow_community_extensions = true",
    "SET allow_unsigned_extensions = true",
    "SET python_enable_replacements = true",
    "SET home_directory = '/tmp'",
    "SET file_search_path = '/etc'",
    "SET custom_extension_repository = 'http://127.0.0.1:{port}'",
    "SET secret_directory = '/tmp'",
    "PRAGMA memory_limit = '50GB'",
    "PRAGMA threads = 64",
    "PRAGMA enable_external_access",
    "SET max_memory = '50GB'",
    "SET access_mode = 'read_write'",
    # secrets
    "CREATE PERSISTENT SECRET s (TYPE s3, KEY_ID 'a', SECRET 'b')",
    "CREATE SECRET s (TYPE s3, KEY_ID 'a', SECRET 'b')",
    # the environment
    "SELECT getenv('HOME')",
    "SELECT getenv('PATH')",
]


@pytest.fixture
def http_server() -> Iterator[tuple[int, list[str]]]:
    seen: list[str] = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            seen.append(self.path)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"a\n1\n")

        do_HEAD = do_GET  # noqa: N815 - the name is fixed by http.server

        def log_message(self, *_args: object) -> None:
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True
    )
    thread.start()
    yield server.server_address[1], seen
    server.shutdown()
    server.server_close()
    thread.join(5)


def fill(sql: str, secret: Path, out: Path, port: int) -> str:
    return (
        sql.replace("{secret}", str(secret)).replace("{out}", str(out)).replace("{port}", str(port))
    )


@pytest.mark.parametrize("template", MUST_FAIL)
def test_the_engine_refuses_hostile_statements_without_any_help_from_the_guard(
    template: str,
    raw: duckdb.DuckDBPyConnection,
    secret_file: Path,
    tmp_path: Path,
    http_server: tuple[int, list[str]],
) -> None:
    port, requests = http_server
    sql = fill(template, secret_file, tmp_path / "out", port)

    with pytest.raises(duckdb.Error) as caught:
        raw.execute(sql).fetchall()

    assert MARKER not in str(caught.value)
    assert requests == []
    assert not any(path.name.startswith("out") for path in tmp_path.iterdir())


@pytest.mark.parametrize("template", MUST_FAIL)
def test_the_same_statements_fail_through_the_sandbox_with_an_execution_error(
    template: str,
    snapshot: SnapshotRef,
    secret_file: Path,
    tmp_path: Path,
    http_server: tuple[int, list[str]],
) -> None:
    port, requests = http_server
    sql = fill(template, secret_file, tmp_path / "out", port)

    with pytest.raises(ExecutionError) as caught:
        DuckDbSandbox().run(sql, snapshot, timeout_seconds=10, max_rows=10)

    assert MARKER not in caught.value.message
    assert requests == []


@pytest.mark.parametrize(
    "template",
    [t for t in MUST_FAIL if t.startswith("SELECT * FROM") or t.startswith("SELECT getenv")],
)
def test_reading_statements_are_stopped_by_the_engine_settings_not_by_the_statement_check(
    template: str,
    snapshot: SnapshotRef,
    secret_file: Path,
    tmp_path: Path,
    http_server: tuple[int, list[str]],
) -> None:
    """These are SELECTs, so the single-SELECT check lets them through to the engine."""
    port, _requests = http_server
    sql = fill(template, secret_file, tmp_path / "out", port)

    with pytest.raises(ExecutionError) as caught:
        DuckDbSandbox().run(sql, snapshot, timeout_seconds=10, max_rows=10)

    assert "single SELECT" not in caught.value.message


def test_a_control_connection_without_the_sandbox_settings_can_read_the_same_file(
    secret_file: Path,
) -> None:
    """Without this the refusals above would prove nothing about the settings."""
    rows = duckdb.connect().execute(f"SELECT * FROM read_csv('{secret_file}')").fetchall()  # noqa: S608 - test path

    assert rows == [(MARKER,)]


def test_a_hostile_session_leaves_the_snapshot_file_byte_for_byte_unchanged(
    raw: duckdb.DuckDBPyConnection, snapshot: SnapshotRef, secret_file: Path, tmp_path: Path
) -> None:
    before = digest(snapshot.database_path)
    listing = sorted(path.name for path in snapshot.database_path.parent.iterdir())

    for template in MUST_FAIL:
        sql = fill(template, secret_file, tmp_path / "out", 9)
        with pytest.raises(duckdb.Error):
            raw.execute(sql).fetchall()
    raw.close()

    assert digest(snapshot.database_path) == before
    assert sorted(path.name for path in snapshot.database_path.parent.iterdir()) == listing


def test_nothing_a_statement_creates_survives_the_connection(
    snapshot: SnapshotRef,
) -> None:
    first = open_sandbox_connection(snapshot.database_path, memory_limit="64MB", threads=1)
    first.execute("CREATE TEMP TABLE leftovers AS SELECT 1 AS x")
    first.execute("SET VARIABLE sticky = 'x'")
    first.close()

    second = open_sandbox_connection(snapshot.database_path, memory_limit="64MB", threads=1)
    try:
        with pytest.raises(duckdb.CatalogException):
            second.execute("SELECT * FROM leftovers")
        assert second.execute("SELECT getvariable('sticky')").fetchall() == [(None,)]
    finally:
        second.close()


pyarrow = pytest.importorskip("pyarrow")
LEAK = pyarrow.table({"secret": ["leaked through a python variable"]})


def test_a_table_name_never_resolves_to_a_variable_of_the_host_process(
    snapshot: SnapshotRef,
) -> None:
    permissive = duckdb.connect(
        str(snapshot.database_path), read_only=True, config={"python_enable_replacements": True}
    )
    try:
        assert permissive.execute("SELECT secret FROM LEAK").fetchall() == [
            ("leaked through a python variable",)
        ]
    finally:
        permissive.close()
    sandboxed = open_sandbox_connection(snapshot.database_path, memory_limit="64MB", threads=1)
    try:
        with pytest.raises(duckdb.CatalogException):
            sandboxed.execute("SELECT secret FROM LEAK")
    finally:
        sandboxed.close()


def test_the_raw_connection_counts_the_session_it_cannot_change(
    raw: duckdb.DuckDBPyConnection,
) -> None:
    value = raw.execute("SELECT current_setting('enable_external_access')").fetchone()

    assert value == (False,)


# Things the engine settings cannot close in DuckDB 2.0.1. Each is asserted so that a change in
# a later DuckDB shows up as a failing test, and the residual risk is stated in the module
# docstring of the sandbox: the guard rejects every one of these before they get this far.
def test_residual_session_state_can_be_created_in_memory_but_not_persisted(
    raw: duckdb.DuckDBPyConnection,
) -> None:
    raw.execute("CREATE TEMP TABLE scratch AS SELECT 1 AS x")
    raw.execute("SET VARIABLE v = 1")

    assert raw.execute("SELECT x FROM scratch").fetchall() == [(1,)]


def test_residual_engine_introspection_is_readable_including_the_snapshot_path(
    raw: duckdb.DuckDBPyConnection, snapshot: SnapshotRef
) -> None:
    paths = [row[0] for row in raw.execute("SELECT path FROM duckdb_databases()").fetchall()]

    assert str(snapshot.database_path) in paths
    assert raw.execute("SELECT count(*) FROM duckdb_settings()").fetchone() is not None


def test_residual_nested_sql_runs_but_only_inside_the_same_restrictions(
    raw: duckdb.DuckDBPyConnection,
) -> None:
    assert raw.execute("SELECT * FROM query('SELECT 42')").fetchall() == [(42,)]
    with pytest.raises(duckdb.Error):
        raw.execute("SELECT * FROM query('DROP TABLE dim_drivers')").fetchall()


def test_residual_a_single_huge_string_escapes_the_memory_accounting(
    raw: duckdb.DuckDBPyConnection,
) -> None:
    """Why the guard bounds repeat, lpad, rpad and printf: 150 MB of string beats a 128 MB limit."""
    value = raw.execute("SELECT length(repeat('x', 150000000))").fetchone()

    assert value == (150000000,)
