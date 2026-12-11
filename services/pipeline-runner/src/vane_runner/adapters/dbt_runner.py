"""The one module that imports dbt: runs ``dbt build`` programmatically."""

import gc

from dbt.adapters.duckdb.connections import DuckDBConnectionManager
from dbt.cli.main import dbtRunner

from vane_runner.ports.dbt import DbtOutcome

_FAILED_STATUSES = frozenset({"error", "fail", "runtime error"})
_MAX_ERROR_CHARS = 1000


class DbtRunnerInvoker:
    """Runs dbt in-process through ``dbtRunner`` and summarises the outcome."""

    def invoke(self, args: list[str]) -> DbtOutcome:
        """Run dbt with ``args`` and release its DuckDB connection afterwards."""
        try:
            result = dbtRunner().invoke([*args, "--quiet", "--no-use-colors"])
        finally:
            _release_duckdb()
        if result.success:
            return DbtOutcome(success=True)
        return DbtOutcome(success=False, error=_describe_failure(result))


def _release_duckdb() -> None:
    """Close the connection dbt-duckdb keeps open between invocations.

    dbt-duckdb holds one DuckDB connection per process and only drops its
    reference at exit, which leaves the database file locked against other
    connections with a different configuration. Dropping the reference and
    collecting it closes the connection now.
    """
    DuckDBConnectionManager.close_all_connections()
    gc.collect()


def _describe_failure(result: object) -> str:
    exception = getattr(result, "exception", None)
    if exception is not None:
        return f"dbt raised {type(exception).__name__}: {exception}"
    failures = [
        f"{item.node.name}: {item.message or item.status}"
        for item in getattr(getattr(result, "result", None), "results", None) or []
        if str(item.status) in _FAILED_STATUSES
    ]
    summary = "; ".join(failures) or "dbt build failed"
    return summary[:_MAX_ERROR_CHARS]
