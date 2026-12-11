"""``SnapshotSource`` over the directory the pipeline runner publishes into."""

import logging
import threading
from collections import OrderedDict
from pathlib import Path

from vane_agent.adapters.snapshot_catalog import load_catalog
from vane_agent.domain.catalog import Catalog
from vane_snapshots import SnapshotError, SnapshotRef, resolve_current, snapshot_ref
from vane_snapshots.health import Health, read_health

logger = logging.getLogger(__name__)


class DirectorySnapshots:
    """Reads the snapshot directory; it never writes to it."""

    def __init__(
        self, directory: Path, *, gold_schema: str = "gold", cached_catalogs: int = 4
    ) -> None:
        """Read from ``directory``.

        Args:
            directory: The snapshot directory.
            gold_schema: The schema dbt builds the Gold models in.
            cached_catalogs: How many snapshots' catalogs to remember.

        """
        self._directory = directory
        self._gold_schema = gold_schema
        self._keep = cached_catalogs
        self._catalogs: OrderedDict[str, Catalog] = OrderedDict()
        self._lock = threading.Lock()

    def current(self) -> SnapshotRef | None:
        """Resolve the ``CURRENT`` pointer."""
        try:
            return resolve_current(self._directory)
        except SnapshotError as error:
            logger.warning("no usable snapshot: %s", error)
            return None

    def open(self, run_id: str) -> SnapshotRef:
        """Return the paths of the snapshot of ``run_id``."""
        return snapshot_ref(self._directory, run_id)

    def catalog(self, snapshot: SnapshotRef) -> Catalog:
        """Load the catalog of ``snapshot``, once."""
        with self._lock:
            catalog = self._catalogs.get(snapshot.run_id)
            if catalog is None:
                catalog = load_catalog(snapshot, self._gold_schema)
                self._catalogs[snapshot.run_id] = catalog
                while len(self._catalogs) > self._keep:
                    self._catalogs.popitem(last=False)
            return catalog

    def health(self) -> Health | None:
        """Read ``health.json``."""
        return read_health(self._directory)
