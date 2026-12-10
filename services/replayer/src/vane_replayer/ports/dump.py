"""Port for reading the source dump."""

from collections.abc import Iterator
from typing import Protocol

from vane_replayer.domain.source import RawRow, SourceTable


class DumpReader(Protocol):
    """Reads the tables of a source dump."""

    def rows(self, table: SourceTable) -> Iterator[RawRow]:
        """Yield the rows of a table, keyed by column name, in file order.

        Every call starts a new pass over the table.
        """
        ...
