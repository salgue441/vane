"""Port for dead-letter statistics."""

from collections.abc import Mapping
from typing import Protocol


class DlqCounter(Protocol):
    """Counts quarantined records."""

    def counts(self) -> Mapping[str, int]:
        """Return the number of dead-letter records by reason; empty if there are none."""
        ...
