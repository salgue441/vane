"""Port for the health record."""

from typing import Protocol

from vane_runner.domain.health import Health


class HealthStore(Protocol):
    """Reads and writes the health record."""

    def read(self) -> Health | None:
        """Return the stored record, or ``None`` if there is none or it is unreadable."""
        ...

    def write(self, health: Health) -> None:
        """Replace the stored record atomically."""
        ...
