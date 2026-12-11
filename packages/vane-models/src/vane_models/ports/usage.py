"""Usage recorder port."""

from typing import Protocol, runtime_checkable

from vane_models.domain.usage import UsageEvent


@runtime_checkable
class UsageRecorder(Protocol):
    """Receives one event per chat call, successful or not."""

    def record(self, event: UsageEvent) -> None:
        """Account for one call."""
        ...
