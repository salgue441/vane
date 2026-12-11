import os
from pathlib import Path

import pytest

from vane_config.adapters.process import heartbeat_from, polling_from


@pytest.mark.parametrize(("value", "expected"), [("1", True), ("true", True), ("0", False)])
def test_polling_is_read_from_the_environment(value: str, expected: bool) -> None:
    assert polling_from({"VANE_CONFIG_POLL": value}) is expected


def test_polling_is_off_by_default() -> None:
    assert polling_from({}) is False


def test_a_beat_creates_the_file_and_refreshes_its_mtime(tmp_path: Path) -> None:
    target = tmp_path / "run" / "heartbeat"
    beat = heartbeat_from({"VANE_HEARTBEAT_FILE": str(target)})

    beat()
    assert target.is_file()

    os.utime(target, (1, 1))
    beat()
    assert target.stat().st_mtime > 1_000_000


def test_without_a_file_a_beat_does_nothing() -> None:
    heartbeat_from({})()
