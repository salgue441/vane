from pathlib import Path

import pytest

from vane_runner.snapshots import (
    SnapshotError,
    SnapshotRef,
    list_snapshots,
    resolve_current,
    snapshot_ref,
)

OLD = "20261210T100000000000Z-aaaaaa"
NEW = "20261210T110000000000Z-bbbbbb"


def write_snapshot(directory: Path, run_id: str, *, manifest: bool = True) -> None:
    (directory / f"gold-{run_id}.duckdb").write_bytes(b"db")
    if manifest:
        (directory / f"manifest-{run_id}.json").write_text("{}")


def test_snapshot_ref_names_the_files_of_a_run(tmp_path: Path) -> None:
    ref = snapshot_ref(tmp_path, OLD)

    assert ref == SnapshotRef(
        OLD, tmp_path / f"gold-{OLD}.duckdb", tmp_path / f"manifest-{OLD}.json"
    )


def test_resolve_current_returns_the_pointed_snapshot(tmp_path: Path) -> None:
    write_snapshot(tmp_path, OLD)
    write_snapshot(tmp_path, NEW)
    (tmp_path / "CURRENT").write_text(f"{OLD}\n")

    assert resolve_current(tmp_path) == snapshot_ref(tmp_path, OLD)


def test_resolve_current_without_a_pointer_fails(tmp_path: Path) -> None:
    with pytest.raises(SnapshotError, match="no snapshot has been published"):
        resolve_current(tmp_path)


def test_resolve_current_in_a_missing_directory_fails(tmp_path: Path) -> None:
    with pytest.raises(SnapshotError, match="no snapshot has been published"):
        resolve_current(tmp_path / "absent")


@pytest.mark.parametrize(
    "content", ["", "../../etc/passwd", "latest", "20261210T100000000000Z-AAAAAA"]
)
def test_resolve_current_rejects_a_malformed_pointer(tmp_path: Path, content: str) -> None:
    (tmp_path / "CURRENT").write_text(content)

    with pytest.raises(SnapshotError, match="malformed"):
        resolve_current(tmp_path)


def test_resolve_current_requires_both_files(tmp_path: Path) -> None:
    write_snapshot(tmp_path, OLD, manifest=False)
    (tmp_path / "CURRENT").write_text(OLD)

    with pytest.raises(SnapshotError, match="missing"):
        resolve_current(tmp_path)


def test_list_snapshots_is_oldest_first_and_ignores_other_files(tmp_path: Path) -> None:
    write_snapshot(tmp_path, NEW)
    write_snapshot(tmp_path, OLD)
    for name in ["health.json", "CURRENT", "gold-notes.duckdb", "gold-x.duckdb.tmp", "readme.md"]:
        (tmp_path / name).write_text("x")
    (tmp_path / "work").mkdir()

    assert [ref.run_id for ref in list_snapshots(tmp_path)] == [OLD, NEW]


def test_list_snapshots_of_a_missing_directory_is_empty(tmp_path: Path) -> None:
    assert list_snapshots(tmp_path / "absent") == []
