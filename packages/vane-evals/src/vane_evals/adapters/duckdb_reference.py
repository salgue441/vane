"""Runs reference queries on the frozen snapshot."""

from collections.abc import Sequence
from pathlib import Path

import duckdb

from vane_evals.ports.reference import ReferenceQueryError


class DuckDbReference:
    """Reads the snapshot database read-only.

    Reference queries are part of the repository, so they run directly rather
    than through the agent's sandbox.
    """

    def __init__(self, database: Path) -> None:
        """Read from ``database``."""
        self._database = database

    def rows(self, sql: str) -> Sequence[tuple[object, ...]]:
        """Return every row of ``sql``.

        Raises:
            ReferenceQueryError: The query cannot be run.

        """
        connection = duckdb.connect(str(self._database), read_only=True)
        try:
            return connection.execute(sql).fetchall()
        except duckdb.Error as error:
            raise ReferenceQueryError(f"reference query failed: {error}\n{sql}") from error
        finally:
            connection.close()
