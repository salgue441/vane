"""Port: where the published data and its description come from."""

from typing import Protocol, runtime_checkable

from vane_agent.domain.catalog import Catalog
from vane_snapshots import SnapshotRef
from vane_snapshots.health import Health


@runtime_checkable
class SnapshotSource(Protocol):
    """The published snapshots of the Gold warehouse."""

    def current(self) -> SnapshotRef | None:
        """Return the published snapshot, or ``None`` when there is none yet."""
        ...

    def open(self, run_id: str) -> SnapshotRef:
        """Return the snapshot of ``run_id``, current or not."""
        ...

    def catalog(self, snapshot: SnapshotRef) -> Catalog:
        """Describe the tables of ``snapshot``."""
        ...

    def health(self) -> Health | None:
        """Return the pipeline's health record, or ``None`` when unreadable."""
        ...
