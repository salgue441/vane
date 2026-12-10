"""Port for persisting the replay position."""

from typing import Protocol

from vane_replayer.domain.progress import Progress


class ProgressStore(Protocol):
    """Remembers how far a live replay got."""

    def load(self) -> Progress | None:
        """Return the saved position, or ``None`` if the replay never started."""
        ...

    def save(self, progress: Progress) -> None:
        """Replace the saved position."""
        ...
