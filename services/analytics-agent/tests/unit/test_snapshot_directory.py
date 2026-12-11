from pathlib import Path

from vane_agent.adapters.snapshot_directory import DirectorySnapshots
from vane_agent.ports.snapshots import SnapshotSource
from vane_agent.testing import GOLD_RUN_ID, build_gold_snapshot

LATER = "20261211T120000000000Z-bbbbbb"


def test_it_is_a_snapshot_source(tmp_path: Path) -> None:
    assert isinstance(DirectorySnapshots(tmp_path), SnapshotSource)


def test_nothing_published_is_not_an_error(tmp_path: Path) -> None:
    source = DirectorySnapshots(tmp_path / "absent")

    assert source.current() is None
    assert source.health() is None


def test_a_new_publish_is_picked_up(tmp_path: Path) -> None:
    build_gold_snapshot(tmp_path)
    source = DirectorySnapshots(tmp_path)
    first = source.current()
    build_gold_snapshot(tmp_path, LATER)
    second = source.current()

    assert first is not None
    assert second is not None
    assert (first.run_id, second.run_id) == (GOLD_RUN_ID, LATER)
    assert source.open(first.run_id) == first


def test_the_catalog_is_loaded_once_per_snapshot(tmp_path: Path) -> None:
    ref = build_gold_snapshot(tmp_path)
    source = DirectorySnapshots(tmp_path)

    first = source.catalog(ref)

    assert first.table("dim_drivers").columns[0].type == "VARCHAR"
    assert source.catalog(ref) is first


def test_only_a_few_catalogs_are_kept(tmp_path: Path) -> None:
    source = DirectorySnapshots(tmp_path, cached_catalogs=1)
    old = build_gold_snapshot(tmp_path)
    new = build_gold_snapshot(tmp_path, LATER)

    first = source.catalog(old)
    source.catalog(new)

    assert source.catalog(old) is not first
