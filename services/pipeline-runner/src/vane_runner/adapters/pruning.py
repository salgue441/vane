"""Retention of published snapshots."""

import contextlib
import logging
from pathlib import Path

from vane_runner.snapshots import SnapshotError, list_snapshots, resolve_current

logger = logging.getLogger(__name__)


def prune_snapshots(snapshot_dir: Path, keep: int) -> None:
    """Delete all but the newest ``keep`` snapshots.

    The snapshot ``CURRENT`` points to is never deleted, even when it is not
    among the newest. Files that are not snapshots are left alone.
    """
    snapshots = list_snapshots(snapshot_dir)
    protected = _current_run_id(snapshot_dir)
    for ref in snapshots[: max(len(snapshots) - keep, 0)]:
        if ref.run_id == protected:
            continue
        for path in (ref.database_path, ref.manifest_path):
            with contextlib.suppress(FileNotFoundError):
                path.unlink()
        logger.info("pruned snapshot %s", ref.run_id)


def _current_run_id(snapshot_dir: Path) -> str | None:
    try:
        return resolve_current(snapshot_dir).run_id
    except SnapshotError:
        return None
