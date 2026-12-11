"""Port for what the runner measures about itself."""

from datetime import datetime
from typing import Protocol


class RunnerMetrics(Protocol):
    """Records the runner's cycles."""

    def cycle_finished(self, outcome: str, seconds: float) -> None:
        """Record a cycle that ended with ``outcome`` after ``seconds``."""
        ...

    def published(self, at: datetime) -> None:
        """Record when the current snapshot was published."""
        ...


class NullMetrics:
    """Measures nothing."""

    def cycle_finished(self, outcome: str, seconds: float) -> None:
        """Ignore it."""

    def published(self, at: datetime) -> None:
        """Ignore it."""
