"""Port: run an already-guarded query against a snapshot."""

from typing import Protocol, runtime_checkable

from vane_agent.domain.results import QueryResult
from vane_snapshots import SnapshotRef


@runtime_checkable
class QueryEngine(Protocol):
    """Executes one read-only query and returns a bounded result."""

    def run(
        self,
        sql: str,
        snapshot: SnapshotRef,
        *,
        timeout_seconds: float,
        max_rows: int,
    ) -> QueryResult:
        """Run ``sql`` against ``snapshot``.

        Implementations must not trust the caller: the statement has been
        through the guard, but the engine enforces read-only, no external
        access, and resource limits on its own.

        Args:
            sql: One statement, normally the guard's output.
            snapshot: The snapshot the caller resolved for this question.
            timeout_seconds: Wall-clock limit; the query is interrupted.
            max_rows: Most rows to return; ``truncated`` tells when there were more.

        Returns:
            The columns, types and at most ``max_rows`` rows.

        Raises:
            ExecutionError: The query failed, timed out or ran out of memory.

        """
        ...
