import shutil
from pathlib import Path

import pytest

from vane_evals.adapters.duckdb_reference import DuckDbReference
from vane_evals.adapters.snapshot_builder import (
    SnapshotBuildError,
    build_snapshot,
    dump_digest,
    snapshot_digest,
)
from vane_snapshots import SnapshotRef, resolve_current

pytestmark = pytest.mark.integration

REPO = Path(__file__).resolve().parents[4]
FIXTURE = REPO / "services" / "replayer" / "tests" / "fixtures" / "weekend"


def test_the_fixture_becomes_a_published_snapshot(fixture_snapshot: SnapshotRef) -> None:
    directory = fixture_snapshot.database_path.parent

    assert resolve_current(directory) == fixture_snapshot
    reference = DuckDbReference(fixture_snapshot.database_path)
    assert reference.rows(
        "SELECT driver_name FROM mart_race_results WHERE is_win AND season_year = 2024"
    ) == [("Max Verstappen",)]
    assert snapshot_digest(directory) == dump_digest(FIXTURE)


def test_the_digest_follows_the_content_of_the_dump(tmp_path: Path) -> None:
    copy = tmp_path / "dump"
    shutil.copytree(FIXTURE, copy)
    assert dump_digest(copy) == dump_digest(FIXTURE)

    with (copy / "formula_one_driver.csv").open("a") as file:
        file.write("\n")

    assert dump_digest(copy) != dump_digest(FIXTURE)


def test_a_directory_that_is_not_a_dump_is_refused(tmp_path: Path) -> None:
    with pytest.raises(SnapshotBuildError, match="formula_one_circuit"):
        build_snapshot(tmp_path, tmp_path / "out", REPO / "warehouse")


def test_a_failing_build_publishes_nothing(tmp_path: Path) -> None:
    out = tmp_path / "out"

    with pytest.raises(SnapshotBuildError, match="dbt"):
        build_snapshot(FIXTURE, out, tmp_path / "no-such-project")

    assert not (out / "CURRENT").exists()
