"""Ports for time and identifiers."""

from datetime import datetime
from typing import Protocol


class Clock(Protocol):
    """A source of time."""

    def now(self) -> datetime:
        """Return the current time, timezone-aware (UTC)."""
        ...

    def monotonic(self) -> float:
        """Return seconds from an arbitrary fixed origin that never goes back."""
        ...


class RunIds(Protocol):
    """Hands out run identifiers that sort chronologically."""

    def next_id(self) -> str:
        """Return a new run id, greater than every id returned before."""
        ...
