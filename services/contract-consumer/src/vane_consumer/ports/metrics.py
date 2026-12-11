"""Port for what the consumer measures about itself."""

from typing import Protocol


class ConsumerMetrics(Protocol):
    """Records the consumer's work."""

    def validated(self, stream: str, count: int) -> None:
        """Record events that were validated and written to Bronze."""
        ...

    def quarantined(self, stream: str, reason: str, count: int) -> None:
        """Record events delivered to the dead-letter queue."""
        ...

    def flushed(self, seconds: float) -> None:
        """Record how long one flush took, successful or not."""
        ...

    def flush_failed(self) -> None:
        """Record a flush that did not deliver everything."""
        ...


class NullMetrics:
    """Measures nothing."""

    def validated(self, stream: str, count: int) -> None:
        """Ignore it."""

    def quarantined(self, stream: str, reason: str, count: int) -> None:
        """Ignore it."""

    def flushed(self, seconds: float) -> None:
        """Ignore it."""

    def flush_failed(self) -> None:
        """Ignore it."""
