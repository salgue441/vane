import json
from datetime import UTC, datetime
from pathlib import Path

from vane_runner.adapters.json_health import JsonHealthStore
from vane_runner.domain.health import Attempt, AttemptStatus, Health, Success
from vane_snapshots import read_health

MOMENT = datetime(2026, 12, 10, 10, 0, 0, tzinfo=UTC)
HEALTH = Health(
    Attempt("r1", AttemptStatus.SUCCESS, MOMENT, None),
    Success("r1", MOMENT),
    {"dim": 3},
    {"bad": 1},
)


def test_write_then_read_round_trips(tmp_path: Path) -> None:
    store = JsonHealthStore(tmp_path)

    store.write(HEALTH)

    assert store.read() == HEALTH


def test_the_file_is_health_json_in_the_documented_shape(tmp_path: Path) -> None:
    JsonHealthStore(tmp_path).write(HEALTH)

    document = json.loads((tmp_path / "health.json").read_text())

    assert set(document) == {
        "last_attempt",
        "last_success",
        "row_counts",
        "dlq_counts",
        "dlq_rate",
        "lap_anomalies",
    }
    assert document["last_attempt"]["status"] == "success"


def test_a_missing_file_reads_as_none(tmp_path: Path) -> None:
    assert JsonHealthStore(tmp_path).read() is None


def test_a_corrupt_file_reads_as_none(tmp_path: Path) -> None:
    (tmp_path / "health.json").write_text("{not json")

    assert JsonHealthStore(tmp_path).read() is None


def test_a_file_of_the_wrong_shape_reads_as_none(tmp_path: Path) -> None:
    (tmp_path / "health.json").write_text('{"last_attempt": 3}')

    assert JsonHealthStore(tmp_path).read() is None


def test_write_creates_the_directory(tmp_path: Path) -> None:
    store = JsonHealthStore(tmp_path / "new" / "dir")

    store.write(HEALTH)

    assert store.read() == HEALTH


def test_what_the_runner_writes_the_snapshot_reader_understands(tmp_path: Path) -> None:
    JsonHealthStore(tmp_path).write(HEALTH)

    reader_view = read_health(tmp_path)

    assert reader_view is not None
    assert reader_view.last_attempt.run_id == HEALTH.last_attempt.run_id
    assert reader_view.last_attempt.finished_at == MOMENT
    assert reader_view.last_success is not None
    assert dict(reader_view.row_counts) == {"dim": 3}
    assert dict(reader_view.dlq_counts) == {"bad": 1}
