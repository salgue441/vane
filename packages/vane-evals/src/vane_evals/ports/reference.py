"""Where the right answers come from."""

from collections.abc import Sequence
from typing import Protocol


class ReferenceQueryError(Exception):
    """A reference query could not be run, so its case cannot be scored."""


class Reference(Protocol):
    """Runs a case's reference query on the frozen snapshot."""

    def rows(self, sql: str) -> Sequence[tuple[object, ...]]:
        """Return every row of ``sql``.

        Raises:
            ReferenceQueryError: The query cannot be run.

        """
        ...
