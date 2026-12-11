"""A frozen snapshot of the committed fixture weekend, built once per session."""

from pathlib import Path

import pytest

from vane_evals.adapters.snapshot_builder import build_snapshot
from vane_snapshots import SnapshotRef

REPO = Path(__file__).resolve().parents[4]
FIXTURE = REPO / "services" / "replayer" / "tests" / "fixtures" / "weekend"
WAREHOUSE = REPO / "warehouse"


@pytest.fixture(scope="session")
def fixture_snapshot(tmp_path_factory: pytest.TempPathFactory) -> SnapshotRef:
    return build_snapshot(FIXTURE, tmp_path_factory.mktemp("eval-snapshot"), WAREHOUSE)
