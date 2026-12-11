import os
from pathlib import Path

import pytest

from vane_runner.adapters.atomic import atomic_write_bytes, atomic_write_text


def test_writes_the_content(tmp_path: Path) -> None:
    atomic_write_text(tmp_path / "f.txt", "hello")

    assert (tmp_path / "f.txt").read_text() == "hello"


def test_replaces_existing_content(tmp_path: Path) -> None:
    target = tmp_path / "f.txt"
    target.write_text("old")

    atomic_write_bytes(target, b"new")

    assert target.read_bytes() == b"new"


def test_leaves_no_temporary_file_behind(tmp_path: Path) -> None:
    atomic_write_text(tmp_path / "f.txt", "x")

    assert [p.name for p in tmp_path.iterdir()] == ["f.txt"]


def test_a_failed_replace_keeps_the_old_file_and_cleans_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "f.txt"
    target.write_text("old")

    def refuse(_src: object, _dst: object) -> None:
        raise OSError("no rename")

    monkeypatch.setattr(os, "replace", refuse)

    with pytest.raises(OSError, match="no rename"):
        atomic_write_text(target, "new")

    assert target.read_text() == "old"
    assert [p.name for p in tmp_path.iterdir()] == ["f.txt"]


def test_the_content_is_complete_before_the_name_appears(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "f.txt"
    seen: list[str] = []
    real_replace = os.replace

    def spy(src: str | os.PathLike[str], dst: str | os.PathLike[str]) -> None:
        seen.append(Path(src).read_text())
        assert not Path(dst).exists()
        real_replace(src, dst)

    monkeypatch.setattr(os, "replace", spy)

    atomic_write_text(target, "complete")

    assert seen == ["complete"]
