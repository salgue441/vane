"""The engine settings of the sandbox, read back from DuckDB itself."""

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import duckdb
import pytest

from vane_agent.adapters import duckdb_sandbox
from vane_agent.adapters.duckdb_sandbox import SandboxConfigurationError, open_sandbox_connection
from vane_snapshots import SnapshotRef


@pytest.fixture
def connection(snapshot: SnapshotRef) -> Iterator[duckdb.DuckDBPyConnection]:
    opened = open_sandbox_connection(snapshot.database_path, memory_limit="96MB", threads=2)
    yield opened
    opened.close()


def setting(connection: duckdb.DuckDBPyConnection, name: str) -> object:
    row = connection.execute(
        "SELECT value FROM duckdb_settings() WHERE name = ?", [name]
    ).fetchone()
    assert row is not None, name
    return row[0]


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("enable_external_access", "false"),
        ("lock_configuration", "true"),
        ("autoload_known_extensions", "false"),
        ("autoinstall_known_extensions", "false"),
        ("allow_community_extensions", "false"),
        ("allow_unsigned_extensions", "false"),
        ("allow_persistent_secrets", "false"),
        ("python_enable_replacements", "false"),
        ("threads", "2"),
        ("async_threads", "1"),
        ("temp_directory", ""),
        ("access_mode", "read_only"),
    ],
)
def test_the_sandbox_applies_the_setting(
    connection: duckdb.DuckDBPyConnection, name: str, expected: str
) -> None:
    assert str(setting(connection, name)).lower() == expected.lower()


def test_the_memory_limit_is_applied(connection: duckdb.DuckDBPyConnection) -> None:
    assert str(setting(connection, "memory_limit")).endswith("MiB")
    assert float(str(setting(connection, "memory_limit")).split()[0]) < 100


def test_the_database_is_attached_read_only(
    connection: duckdb.DuckDBPyConnection, snapshot: SnapshotRef
) -> None:
    row = connection.execute(
        "SELECT readonly FROM duckdb_databases() WHERE path = ?", [str(snapshot.database_path)]
    ).fetchone()

    assert row == (True,)


def test_a_missing_database_is_an_error_not_a_new_empty_one(tmp_path: Path) -> None:
    missing = tmp_path / "absent.duckdb"

    with pytest.raises(duckdb.IOException):
        open_sandbox_connection(missing, memory_limit="96MB", threads=1)

    assert not missing.exists()


def test_the_local_filesystem_is_disabled_and_the_lock_is_the_last_statement(
    snapshot: SnapshotRef, monkeypatch: pytest.MonkeyPatch
) -> None:
    """DuckDB reads ``disabled_filesystems`` back as empty, so the statements are observed."""
    real_connect = duckdb.connect
    statements: list[str] = []

    class Recording:
        def __init__(self, inner: duckdb.DuckDBPyConnection) -> None:
            self._inner = inner

        def execute(self, sql: str) -> object:
            statements.append(sql)
            return self._inner.execute(sql)

        def close(self) -> None:
            self._inner.close()

    monkeypatch.setattr(duckdb, "connect", lambda *a, **k: Recording(real_connect(*a, **k)))

    open_sandbox_connection(snapshot.database_path, memory_limit="96MB", threads=1).close()

    assert [sql for sql in statements if sql.startswith("SET")] == [
        "SET disabled_filesystems = 'LocalFileSystem'",
        "SET lock_configuration = true",
    ]


def test_a_second_connection_to_the_same_snapshot_is_locked_too(snapshot: SnapshotRef) -> None:
    first = open_sandbox_connection(snapshot.database_path, memory_limit="96MB", threads=2)
    second = open_sandbox_connection(snapshot.database_path, memory_limit="96MB", threads=2)
    try:
        with pytest.raises(duckdb.InvalidInputException, match="locked"):
            second.execute("SET enable_external_access = true")
        assert second.execute("SELECT count(*) FROM dim_drivers").fetchall() == [(6,)]
    finally:
        first.close()
        second.close()


def test_a_snapshot_already_open_with_another_configuration_is_refused(
    snapshot: SnapshotRef,
) -> None:
    permissive = duckdb.connect(str(snapshot.database_path), read_only=True)
    try:
        with pytest.raises(duckdb.ConnectionException, match="different configuration"):
            open_sandbox_connection(snapshot.database_path, memory_limit="96MB", threads=2)
    finally:
        permissive.close()


def test_a_connection_that_cannot_be_proven_locked_is_closed_and_refused(
    snapshot: SnapshotRef, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(duckdb_sandbox, "_is_locked", lambda _connection: False)
    opened: list[duckdb.DuckDBPyConnection] = []
    real_connect = duckdb.connect

    def recording_connect(*args: Any, **kwargs: Any) -> duckdb.DuckDBPyConnection:
        connection = real_connect(*args, **kwargs)
        opened.append(connection)
        return connection

    monkeypatch.setattr(duckdb, "connect", recording_connect)

    with pytest.raises(SandboxConfigurationError):
        open_sandbox_connection(snapshot.database_path, memory_limit="96MB", threads=2)

    with pytest.raises(duckdb.ConnectionException):
        opened[0].execute("SELECT 1")
