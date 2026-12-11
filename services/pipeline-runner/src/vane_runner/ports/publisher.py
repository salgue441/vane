"""Port for publishing and retaining snapshots."""

from pathlib import Path
from typing import Protocol


class SnapshotPublisher(Protocol):
    """Makes a built working database visible to readers."""

    def publish(self, run_id: str) -> Path:
        """Publish the working database as snapshot ``run_id``.

        Readers see either the previous snapshot or the complete new one.

        Returns:
            Path of the published database file.

        Raises:
            PublishError: Nothing was published.

        """
        ...

    def prune(self, keep: int) -> None:
        """Delete all but the newest ``keep`` snapshots, never the current one."""
        ...
