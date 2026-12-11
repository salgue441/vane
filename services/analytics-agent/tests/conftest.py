"""Shared fixtures: the catalog and snapshot of the fixture Gold warehouse."""

from pathlib import Path

import pytest

from vane_agent.domain.catalog import Catalog
from vane_agent.testing import build_gold_snapshot, gold_manifest
from vane_snapshots import SnapshotRef


@pytest.fixture(scope="session")
def catalog() -> Catalog:
    """The catalog of the fixture Gold warehouse, without column types."""
    return Catalog.from_manifest(gold_manifest())


@pytest.fixture
def snapshot(tmp_path: Path) -> SnapshotRef:
    """A freshly built fixture Gold snapshot."""
    return build_gold_snapshot(tmp_path / "snapshots")
