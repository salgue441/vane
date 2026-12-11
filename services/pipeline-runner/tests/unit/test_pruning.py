from pathlib import Path

from vane_runner.adapters.pruning import prune_snapshots
from vane_runner.snapshots import list_snapshots

IDS = [f"20261210T1{n}0000000000Z-{n:06x}" for n in range(6)]


def populate(directory: Path, run_ids: list[str], current: str | None = None) -> None:
    for run_id in run_ids:
        (directory / f"gold-{run_id}.duckdb").write_bytes(b"db")
        (directory / f"manifest-{run_id}.json").write_text("{}")
    if current:
        (directory / "CURRENT").write_text(current)


def remaining(directory: Path) -> list[str]:
    return [ref.run_id for ref in list_snapshots(directory)]


def test_the_newest_snapshots_are_kept(tmp_path: Path) -> None:
    populate(tmp_path, IDS, current=IDS[-1])

    prune_snapshots(tmp_path, keep=2)

    assert remaining(tmp_path) == IDS[-2:]


def test_manifests_of_pruned_snapshots_go_too(tmp_path: Path) -> None:
    populate(tmp_path, IDS[:3], current=IDS[2])

    prune_snapshots(tmp_path, keep=1)

    assert sorted(p.name for p in tmp_path.glob("manifest-*")) == [f"manifest-{IDS[2]}.json"]


def test_fewer_snapshots_than_the_limit_are_all_kept(tmp_path: Path) -> None:
    populate(tmp_path, IDS[:2], current=IDS[1])

    prune_snapshots(tmp_path, keep=5)

    assert remaining(tmp_path) == IDS[:2]


def test_the_current_snapshot_survives_even_when_it_is_old(tmp_path: Path) -> None:
    populate(tmp_path, IDS, current=IDS[0])

    prune_snapshots(tmp_path, keep=2)

    assert remaining(tmp_path) == [IDS[0], *IDS[-2:]]


def test_unrelated_files_are_left_alone(tmp_path: Path) -> None:
    populate(tmp_path, IDS[:3], current=IDS[2])
    others = ["health.json", "notes.txt", "gold-notes.duckdb", ".gold-x.staging"]
    for name in others:
        (tmp_path / name).write_text("x")
    (tmp_path / "work").mkdir()
    (tmp_path / "work" / "work.duckdb").write_text("x")

    prune_snapshots(tmp_path, keep=1)

    assert all((tmp_path / name).exists() for name in [*others, "CURRENT", "work/work.duckdb"])


def test_pruning_without_a_current_pointer_still_keeps_the_newest(tmp_path: Path) -> None:
    populate(tmp_path, IDS[:4])

    prune_snapshots(tmp_path, keep=2)

    assert remaining(tmp_path) == IDS[2:4]


def test_a_missing_directory_is_not_an_error(tmp_path: Path) -> None:
    prune_snapshots(tmp_path / "absent", keep=2)


def test_a_snapshot_without_a_manifest_is_still_pruned(tmp_path: Path) -> None:
    populate(tmp_path, IDS[:2], current=IDS[1])
    (tmp_path / f"manifest-{IDS[0]}.json").unlink()

    prune_snapshots(tmp_path, keep=1)

    assert remaining(tmp_path) == [IDS[1]]
