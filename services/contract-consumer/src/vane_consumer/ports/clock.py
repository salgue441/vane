"""Port for time, so flush timing is testable."""

from datetime import datetime
from typing import Protocol


class Clock(Protocol):
    """Provides the current time and a way to wait."""

    def now(self) -> datetime:
        """Return the current time as a timezone-aware UTC datetime."""
        ...

    def sleep(self, seconds: float) -> None:
        """Wait for ``seconds``."""
        ...
