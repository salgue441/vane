"""Read-only, resource-limited DuckDB execution of untrusted queries.

The guard is the first line of defence; this module is the one that holds
when the guard is wrong. Each query gets its own connection to the snapshot
file, opened read-only with external access, extension loading, secrets and
filesystem switched off and the configuration locked, so the query cannot undo
any of it. A worker thread runs the query and the caller interrupts it when it
overruns; the connection is closed when the query is done.
"""

import logging
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import duckdb

from vane_agent.domain.errors import ExecutionError, ExecutionErrorKind
from vane_agent.domain.results import QueryResult
from vane_snapshots import SnapshotRef

logger = logging.getLogger(__name__)

_MAX_MESSAGE_CHARS = 500
_OPEN_LOCK = threading.Lock()


def open_sandbox_connection(
    database_path: Path, *, memory_limit: str, threads: int
) -> duckdb.DuckDBPyConnection:
    """Open ``database_path`` read-only with every escape hatch closed.

    Settings, all verified against DuckDB 2.0.1:

    - ``access_mode`` read-only: opened with ``read_only=True``.
    - ``enable_external_access=false``: no local files, no network, no
      ``ATTACH``, ``COPY``, ``INSTALL`` or ``LOAD`` of anything outside.
    - ``autoload_known_extensions`` and ``autoinstall_known_extensions`` off.
    - ``allow_community_extensions``, ``allow_unsigned_extensions`` and
      ``allow_persistent_secrets`` off.
    - ``python_enable_replacements=false``: a table name never resolves to a
      Python variable of the host process.
    - ``memory_limit`` and ``threads`` as given; ``temp_directory`` empty, so
      nothing spills to disk and an oversized query fails instead.
    - ``async_threads=1``: the default of 64 I/O threads is no use for one
      local file and reserves about 2 GB of address space for their stacks.
    - ``disabled_filesystems=LocalFileSystem`` once the file is open.
    - ``lock_configuration=true`` last, so none of the above can be changed.

    Connections to one file share a DuckDB instance, so ``memory_limit`` and
    ``threads`` bound the queries running on a snapshot together, not each.

    Args:
        database_path: Path of the snapshot file.
        memory_limit: DuckDB memory limit such as ``"512MB"``.
        threads: Worker threads for the engine.

    Returns:
        A configured, locked connection the caller must close.

    Raises:
        duckdb.Error: The file cannot be opened, or another configuration holds it.
        SandboxConfigurationError: The connection could not be proven locked down.

    """
    with _OPEN_LOCK:
        connection = duckdb.connect(
            str(database_path),
            read_only=True,
            config={
                "enable_external_access": False,
                "autoload_known_extensions": False,
                "autoinstall_known_extensions": False,
                "allow_community_extensions": False,
                "allow_unsigned_extensions": False,
                "allow_persistent_secrets": False,
                "python_enable_replacements": False,
                "memory_limit": memory_limit,
                "threads": threads,
                "async_threads": 1,
                "temp_directory": "",
            },
        )
        try:
            _lock_down(connection)
        except (duckdb.Error, SandboxConfigurationError):
            connection.close()
            raise
    return connection


class SandboxConfigurationError(RuntimeError):
    """A connection could not be proven to be locked down; it was closed."""


def _lock_down(connection: duckdb.DuckDBPyConnection) -> None:
    """Apply the post-connect settings and check the connection really is locked.

    DuckDB shares one database instance between connections to the same file
    that were opened with the same configuration, so a second concurrent query
    finds the instance already locked: the statements are skipped for it, and
    the settings are verified either way. A different configuration is refused
    by DuckDB itself.
    """
    if not _is_locked(connection):
        connection.execute("SET disabled_filesystems = 'LocalFileSystem'")
        connection.execute("SET lock_configuration = true")
    if not _is_locked(connection):
        raise SandboxConfigurationError("the connection is not locked down")


def _is_locked(connection: duckdb.DuckDBPyConnection) -> bool:
    row = connection.execute(
        "SELECT current_setting('enable_external_access'), current_setting('lock_configuration')"
    ).fetchone()
    return row == (False, True)


@dataclass(slots=True)
class _Execution:
    """What the worker thread leaves behind for the caller."""

    columns: tuple[str, ...] = ()
    types: tuple[str, ...] = ()
    rows: list[tuple[object, ...]] = field(default_factory=list)
    error: BaseException | None = None


class DuckDbSandbox:
    """``QueryEngine`` that runs each query on its own locked, read-only connection."""

    def __init__(
        self,
        *,
        memory_limit: str = "512MB",
        threads: int = 2,
        grace_seconds: float = 5.0,
    ) -> None:
        """Configure the limits every query gets.

        Args:
            memory_limit: DuckDB memory limit for one query.
            threads: Engine threads for one query.
            grace_seconds: How long to wait for an interrupted query to stop
                before reporting the timeout anyway.

        """
        self._memory_limit = memory_limit
        self._threads = threads
        self._grace_seconds = grace_seconds

    def run(
        self,
        sql: str,
        snapshot: SnapshotRef,
        *,
        timeout_seconds: float,
        max_rows: int,
    ) -> QueryResult:
        """Run ``sql`` against ``snapshot`` read-only and return at most ``max_rows`` rows.

        Args:
            sql: One SELECT statement.
            snapshot: The snapshot to read.
            timeout_seconds: Wall-clock limit; the query is interrupted after it.
            max_rows: Most rows to return.

        Returns:
            The result, ``truncated`` when the query had more rows.

        Raises:
            ValueError: ``timeout_seconds`` or ``max_rows`` is not positive.
            ExecutionError: The statement is not a single SELECT, the engine
                refused or failed it, it timed out, or it ran out of memory.

        """
        if not timeout_seconds > 0 or max_rows <= 0:
            raise ValueError("timeout_seconds and max_rows must be positive")
        started = time.perf_counter()
        connection = self._open(snapshot)
        try:
            _require_single_select(connection, sql)
            execution = self._execute(connection, sql, timeout_seconds, max_rows + 1)
        except duckdb.Error as error:
            raise _translate(error, snapshot) from error
        finally:
            connection.close()
        return _result(execution, max_rows, (time.perf_counter() - started) * 1000)

    def _open(self, snapshot: SnapshotRef) -> duckdb.DuckDBPyConnection:
        try:
            return open_sandbox_connection(
                snapshot.database_path, memory_limit=self._memory_limit, threads=self._threads
            )
        except duckdb.Error as error:
            raise _translate(error, snapshot) from error
        except SandboxConfigurationError as error:
            raise ExecutionError(ExecutionErrorKind.OTHER, str(error)) from error

    def _execute(
        self,
        connection: duckdb.DuckDBPyConnection,
        sql: str,
        timeout_seconds: float,
        fetch: int,
    ) -> _Execution:
        execution = _Execution()
        worker = threading.Thread(
            target=_work, args=(connection, sql, fetch, execution), name="vane-sandbox", daemon=True
        )
        worker.start()
        worker.join(timeout_seconds)
        if worker.is_alive():
            self._stop(connection, worker, timeout_seconds)
        if execution.error is not None:
            raise execution.error
        return execution

    def _stop(
        self,
        connection: duckdb.DuckDBPyConnection,
        worker: threading.Thread,
        timeout_seconds: float,
    ) -> None:
        connection.interrupt()
        worker.join(self._grace_seconds)
        if worker.is_alive():
            logger.error("sandbox query ignored the interrupt for %.1f s", self._grace_seconds)
            raise ExecutionError(
                ExecutionErrorKind.TIMEOUT,
                f"the query exceeded {timeout_seconds:g} s and did not stop when interrupted",
            )
        raise ExecutionError(
            ExecutionErrorKind.TIMEOUT, f"the query was stopped after {timeout_seconds:g} s"
        )


def _work(
    connection: duckdb.DuckDBPyConnection, sql: str, fetch: int, execution: _Execution
) -> None:
    try:
        cursor = connection.execute(sql)
        description = cursor.description or []
        execution.columns = tuple(str(entry[0]) for entry in description)
        execution.types = tuple(str(entry[1]) for entry in description)
        execution.rows = cursor.fetchmany(fetch)
    except (
        BaseException
    ) as error:  # the caller re-raises it; nothing may die silently with the thread
        execution.error = error


def _require_single_select(connection: duckdb.DuckDBPyConnection, sql: str) -> None:
    statements = connection.extract_statements(sql)
    if len(statements) != 1 or statements[0].type != duckdb.StatementType.SELECT:
        raise ExecutionError(
            ExecutionErrorKind.OTHER, "only a single SELECT statement may be executed"
        )


def _result(execution: _Execution, max_rows: int, elapsed_ms: float) -> QueryResult:
    return QueryResult(
        execution.columns,
        execution.types,
        tuple(execution.rows[:max_rows]),
        truncated=len(execution.rows) > max_rows,
        elapsed_ms=elapsed_ms,
    )


def _translate(error: duckdb.Error, snapshot: SnapshotRef) -> ExecutionError:
    message = str(error).replace(str(snapshot.database_path), "<snapshot>")
    message = message.replace(str(snapshot.database_path.parent), "<snapshots>")
    return ExecutionError(_kind(error), message[:_MAX_MESSAGE_CHARS])


def _kind(error: duckdb.Error) -> ExecutionErrorKind:
    if isinstance(error, duckdb.ParserException):
        return ExecutionErrorKind.SYNTAX
    if isinstance(error, duckdb.BinderException | duckdb.CatalogException):
        return ExecutionErrorKind.BINDER
    if isinstance(error, duckdb.OutOfMemoryException):
        return ExecutionErrorKind.MEMORY
    return ExecutionErrorKind.OTHER
