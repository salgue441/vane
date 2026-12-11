"""Port for reading the lap features that are scored for anomalies."""

from collections.abc import Sequence
from typing import Protocol

from vane_runner.domain.anomaly import SessionLaps


class LapFeatureReader(Protocol):
    """Reads lap features from a freshly built warehouse."""

    def sessions(self, limit: int) -> Sequence[SessionLaps]:
        """Return the ``limit`` most recent race sessions with laps, newest first."""
        ...
