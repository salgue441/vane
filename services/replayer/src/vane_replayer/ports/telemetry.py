"""Port for publishing telemetry straight to the broker."""

from typing import Protocol

from vane_replayer.domain.telemetry import Sample


class PublishError(OSError):
    """Telemetry could not be delivered to the broker."""


class TelemetryPublisher(Protocol):
    """Sends telemetry messages, at least once."""

    def publish(self, sample: Sample) -> None:
        """Queue a message."""
        ...

    def flush(self) -> None:
        """Wait until every queued message is delivered.

        Raises:
            PublishError: Some message could not be delivered.

        """
        ...
