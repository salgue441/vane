"""Port for writing the operational database."""

from collections.abc import Mapping, Sequence
from contextlib import AbstractContextManager
from typing import Protocol
from uuid import UUID

from vane_replayer.domain.events import Scalar
from vane_replayer.domain.rows import Row
from vane_replayer.domain.tables import Table


class OperationalStore(Protocol):
    """Writes operational rows. Every write is idempotent."""

    def upsert(self, table: Table, rows: Sequence[Row]) -> None:
        """Insert rows, or overwrite those whose id already exists.

        A session's status and an entry's finality never move backwards.
        """
        ...

    def update(self, table: Table, row_id: UUID, changes: Mapping[str, Scalar]) -> None:
        """Change columns of an existing row."""
        ...

    def set_drift(self, target: Table | None) -> None:
        """Give ``target`` the schema-drift column and take it from every other table.

        Calling it again with the same target changes nothing.
        """
        ...

    def transaction(self) -> AbstractContextManager[object]:
        """Group the writes made inside the block, and any progress saved with them.

        Everything commits together or not at all.
        """
        ...
