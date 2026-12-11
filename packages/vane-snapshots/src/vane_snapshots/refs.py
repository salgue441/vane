"""Where published Gold snapshots live and how a reader finds the current one.

This module is pure file-name and pointer logic with no dbt or DuckDB import,
so any reader of the snapshot directory can use it. A run id is
``YYYYMMDDTHHMMSSffffffZ-<6 hex>``, which sorts chronologically as a string.

Layout of ``VANE_SNAPSHOT_DIR``: ``gold-<run_id>.duckdb``,
``manifest-<run_id>.json``, ``CURRENT`` (the run id, replaced atomically) and
``health.json``.
"""

import re
from dataclasses import dataclass
from pathlib import Path

RUN_ID_PATTERN = re.compile(r"\d{8}T\d{12}Z-[0-9a-f]{6}")
CURRENT_NAME = "CURRENT"
HEALTH_NAME = "health.json"
_DATABASE_PREFIX = "gold-"
_DATABASE_SUFFIX = ".duckdb"


class SnapshotError(Exception):
    """The snapshot directory has no usable current snapshot."""


@dataclass(frozen=True, slots=True)
class SnapshotRef:
    """One published snapshot.

    Attributes:
        run_id: Identifier of the run that produced the snapshot.
        database_path: The ``gold-<run_id>.duckdb`` file; open it read-only.
        manifest_path: The dbt ``manifest.json`` of that run.

    """

    run_id: str
    database_path: Path
    manifest_path: Path


def snapshot_ref(snapshot_dir: Path, run_id: str) -> SnapshotRef:
    """Return the paths a snapshot of ``run_id`` has in ``snapshot_dir``."""
    return SnapshotRef(
        run_id,
        snapshot_dir / f"{_DATABASE_PREFIX}{run_id}{_DATABASE_SUFFIX}",
        snapshot_dir / f"manifest-{run_id}.json",
    )


def resolve_current(snapshot_dir: Path) -> SnapshotRef:
    """Resolve the ``CURRENT`` pointer to the snapshot it names.

    Publishing writes the snapshot files completely before it replaces
    ``CURRENT``, so the files named here are always a complete snapshot.

    Args:
        snapshot_dir: The snapshot directory.

    Returns:
        The current snapshot.

    Raises:
        SnapshotError: Nothing is published yet, the pointer is malformed, or
            the files it names are missing.

    """
    try:
        run_id = (snapshot_dir / CURRENT_NAME).read_text(encoding="utf-8").strip()
    except FileNotFoundError as error:
        raise SnapshotError(f"no snapshot has been published in {snapshot_dir}") from error
    if not RUN_ID_PATTERN.fullmatch(run_id):
        raise SnapshotError(f"{CURRENT_NAME} is malformed: {run_id!r}")
    ref = snapshot_ref(snapshot_dir, run_id)
    if not (ref.database_path.is_file() and ref.manifest_path.is_file()):
        raise SnapshotError(f"files of snapshot {run_id} are missing")
    return ref


def list_snapshots(snapshot_dir: Path) -> list[SnapshotRef]:
    """List snapshot databases in ``snapshot_dir``, oldest first.

    Files that are not ``gold-<run_id>.duckdb`` are ignored.
    """
    if not snapshot_dir.is_dir():
        return []
    run_ids = sorted(
        name.removeprefix(_DATABASE_PREFIX).removesuffix(_DATABASE_SUFFIX)
        for name in (path.name for path in snapshot_dir.iterdir() if path.is_file())
        if name.startswith(_DATABASE_PREFIX) and name.endswith(_DATABASE_SUFFIX)
    )
    return [
        snapshot_ref(snapshot_dir, run_id) for run_id in run_ids if RUN_ID_PATTERN.fullmatch(run_id)
    ]
