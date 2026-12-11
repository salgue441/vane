"""Runs the warehouse dbt project in process against local Bronze files."""

import gc
import json
import os
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import duckdb
from dbt.adapters.duckdb.connections import DuckDBConnectionManager
from dbt.cli.main import dbtRunner, dbtRunnerResult

from warehouse.tests_py.paths import WAREHOUSE_DIR

_S3_VARIABLES = (
    "VANE_S3_ENDPOINT",
    "VANE_S3_ACCESS_KEY",
    "VANE_S3_SECRET_KEY",
    "VANE_S3_BUCKET",
    "VANE_BRONZE_ROOT",
)


@dataclass(frozen=True, slots=True)
class DbtRun:
    """Outcome of one dbt invocation.

    Attributes:
        success: Whether dbt reported success.
        result: The raw runner result.
        database: DuckDB file the build wrote.

    """

    success: bool
    result: dbtRunnerResult
    database: Path

    def failures(self) -> list[str]:
        """Return ``name: message`` for every failing node."""
        found: list[str] = []
        nodes = getattr(self.result.result, "results", None) or []
        for node in nodes:
            if str(node.status) in {"error", "fail"}:
                found.append(f"{node.node.name}: {node.message}")
        if self.result.exception is not None:
            found.append(str(self.result.exception))
        return found


@contextmanager
def _environment(database: Path) -> Iterator[None]:
    saved = {key: os.environ.get(key) for key in (*_S3_VARIABLES, "VANE_WORK_DB")}
    for key in _S3_VARIABLES:
        os.environ.pop(key, None)
    os.environ["VANE_WORK_DB"] = str(database)
    try:
        yield
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def release_database() -> None:
    """Drop dbt's hold on the DuckDB file so the test can open it itself."""
    DuckDBConnectionManager.close_all_connections()  # type: ignore[no-untyped-call]  # untyped upstream
    gc.collect()


def run_dbt(
    command: Sequence[str],
    *,
    bronze_root: Path | str,
    workdir: Path,
    extra_vars: Mapping[str, Any] | None = None,
) -> DbtRun:
    """Run ``dbt <command>`` against ``bronze_root`` with a fresh work database.

    ``target/`` and ``logs/`` go to ``workdir``. The database is
    ``workdir/work.duckdb``; an existing file is reused so a second call can
    build on the first.
    """
    database = workdir / "work.duckdb"
    variables = {"bronze_root": str(bronze_root), **(extra_vars or {})}
    args = [
        *command,
        "--project-dir",
        str(WAREHOUSE_DIR),
        "--profiles-dir",
        str(WAREHOUSE_DIR),
        "--target-path",
        str(workdir / "target"),
        "--log-path",
        str(workdir / "logs"),
        "--vars",
        json.dumps(variables),
        "--quiet",
        "--no-use-colors",
    ]
    with _environment(database):
        result = dbtRunner().invoke(args)
        release_database()
    return DbtRun(result.success, result, database)


def query(database: Path, sql: str) -> list[tuple[Any, ...]]:
    """Run a query on a built database and return all rows."""
    release_database()
    connection = duckdb.connect(str(database), read_only=True)
    try:
        return connection.execute(sql).fetchall()
    finally:
        connection.close()
