"""The on-disk cache of downloaded recordings."""

from pathlib import Path

from vane_replayer.adapters.openf1_cache import FileRecordingCache
from vane_replayer.domain.recording import RecordingMeta


def test_records_round_trip(tmp_path: Path) -> None:
    cache = FileRecordingCache(tmp_path)
    assert not cache.has(7, "laps")

    cache.write(7, "laps", [{"lap_number": 1}])

    assert cache.has(7, "laps")
    assert cache.read(7, "laps") == [{"lap_number": 1}]
    assert [p.name for p in (tmp_path / "7").iterdir()] == ["laps.json.gz"]


def test_files_are_readable_by_other_users(tmp_path: Path) -> None:
    cache = FileRecordingCache(tmp_path)

    cache.write(7, "laps", [])
    cache.finish(RecordingMeta("session_x", 7, 2))

    for path in (tmp_path / "7").iterdir():
        assert path.stat().st_mode & 0o004, path


def test_only_finished_recordings_are_listed(tmp_path: Path) -> None:
    cache = FileRecordingCache(tmp_path)
    cache.write(7, "laps", [])
    cache.write(8, "laps", [])

    cache.finish(RecordingMeta("session_x", 8, 2))

    assert cache.finished() == [RecordingMeta("session_x", 8, 2)]


def test_a_cache_that_does_not_exist_is_empty(tmp_path: Path) -> None:
    assert FileRecordingCache(tmp_path / "nothing").finished() == []
