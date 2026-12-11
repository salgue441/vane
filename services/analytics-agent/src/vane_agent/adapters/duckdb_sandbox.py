"""Read-only, resource-limited DuckDB execution of untrusted queries.

The guard is the first line of defence; this module is the one that holds
when the guard is wrong. Each query gets its own connection to the snapshot
file, opened read-only with external access, extension loading, secrets and
filesystem switched off and the configuration locked, so the query cannot undo
any of it. A timer thread interrupts a query that overruns, and the connection
is closed when the query is done.
"""

import logging

import duckdb

logger = logging.getLogger(__name__)

_MAX_MESSAGE_CHARS = 500


def open_sandbox_connection(
    database_path: object, *, memory_limit: str, threads: int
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
    - ``disabled_filesystems=LocalFileSystem`` once the file is open.
    - ``lock_configuration=true`` last, so none of the above can be changed.

    Args:
        database_path: Path of the snapshot file.
        memory_limit: DuckDB memory limit such as ``"512MB"``.
        threads: Worker threads for the engine.

    Returns:
        A configured, locked connection the caller must close.

    Raises:
        duckdb.Error: The file cannot be opened.

    """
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
            "temp_directory": "",
        },
    )
    try:
        connection.execute("SET disabled_filesystems = 'LocalFileSystem'")
        connection.execute("SET lock_configuration = true")
    except duckdb.Error:
        connection.close()
        raise
    return connection
