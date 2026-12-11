"""The engine settings of the sandbox, read back from DuckDB itself."""

from collections.abc import Iterator
from pathlib import Path

import duckdb
import pytest
from vane_agent.adapters.duckdb_sandbox import open_sandbox_connection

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
        ("temp_directory", ""),
        ("disabled_filesystems", "LocalFileSystem"),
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
