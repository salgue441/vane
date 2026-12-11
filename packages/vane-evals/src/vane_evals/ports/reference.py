"""Where the right answers come from."""

from collections.abc import Sequence
from typing import Protocol


class Reference(Protocol):
    """Runs a case's reference query on the frozen snapshot."""

    def rows(self, sql: str) -> Sequence[tuple[object, ...]]:
        """Return every row of ``sql``."""
        ...
