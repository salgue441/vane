import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from vane_snapshots import Attempt, AttemptStatus, DlqRate, Health, Success, read_health

MOMENT = datetime(2026, 12, 10, 10, 0, 0, tzinfo=UTC)
DOCUMENT: dict[str, Any] = {
    "last_attempt": {
        "run_id": "20261210T100000000000Z-aaaaaa",
        "status": "success",
        "finished_at": "2026-12-10T10:00:00Z",
        "error": None,
    },
    "last_success": {
        "run_id": "20261210T100000000000Z-aaaaaa",
        "finished_at": "2026-12-10T10:00:00Z",
    },
    "row_counts": {"dim_drivers": 3},
    "dlq_counts": {"bad_json": 2},
}


def write(directory: Path, document: object) -> None:
    (directory / "health.json").write_text(json.dumps(document), encoding="utf-8")


def test_a_documented_file_is_read_into_typed_values(tmp_path: Path) -> None:
    write(tmp_path, DOCUMENT)

    assert read_health(tmp_path) == Health(
        Attempt("20261210T100000000000Z-aaaaaa", AttemptStatus.SUCCESS, MOMENT, None),
        Success("20261210T100000000000Z-aaaaaa", MOMENT),
        {"dim_drivers": 3},
        {"bad_json": 2},
    )


def test_a_failed_first_attempt_has_no_last_success(tmp_path: Path) -> None:
    failed = {
        **DOCUMENT,
        "last_attempt": {**DOCUMENT["last_attempt"], "status": "failed", "error": "boom"},
        "last_success": None,
    }
    write(tmp_path, failed)

    health = read_health(tmp_path)

    assert health is not None
    assert health.last_success is None
    assert health.last_attempt.status is AttemptStatus.FAILED
    assert health.last_attempt.error == "boom"


def test_a_missing_file_is_none(tmp_path: Path) -> None:
    assert read_health(tmp_path) is None


def test_a_missing_directory_is_none(tmp_path: Path) -> None:
    assert read_health(tmp_path / "absent") is None


def test_a_file_that_is_not_json_is_none(tmp_path: Path) -> None:
    (tmp_path / "health.json").write_text("{not json")

    assert read_health(tmp_path) is None


def test_a_file_that_is_not_utf8_is_none(tmp_path: Path) -> None:
    (tmp_path / "health.json").write_bytes(b"\xff\xfe\x00")

    assert read_health(tmp_path) is None


@pytest.mark.parametrize(
    "document",
    [
        [],
        "text",
        None,
        {},
        {**DOCUMENT, "last_attempt": None},
        {**DOCUMENT, "last_attempt": {**DOCUMENT["last_attempt"], "status": "paused"}},
        {**DOCUMENT, "last_attempt": {**DOCUMENT["last_attempt"], "finished_at": "yesterday"}},
        {**DOCUMENT, "row_counts": {"dim": "many"}},
        {**DOCUMENT, "row_counts": []},
        {**DOCUMENT, "row_counts": {"dim": True}},
        {**DOCUMENT, "last_attempt": {**DOCUMENT["last_attempt"], "error": 5}},
        {**DOCUMENT, "last_attempt": {**DOCUMENT["last_attempt"], "run_id": 7}},
        {**DOCUMENT, "last_success": "yes"},
        {key: value for key, value in DOCUMENT.items() if key != "dlq_counts"},
    ],
)
def test_a_document_of_the_wrong_shape_is_none(tmp_path: Path, document: object) -> None:
    write(tmp_path, document)

    assert read_health(tmp_path) is None


def test_a_directory_named_health_json_is_none(tmp_path: Path) -> None:
    (tmp_path / "health.json").mkdir()

    assert read_health(tmp_path) is None


DLQ_RATE: dict[str, Any] = {
    "bucket_seconds": 60,
    "zscore_threshold": 3.5,
    "max_zscore": 8.2,
    "spike": True,
    "series": [{"start": "2026-12-10T09:59:00Z", "count": 40, "zscore": 8.2, "is_spike": True}],
}
LAP_ANOMALIES: dict[str, Any] = {"score_threshold": 0.1, "sessions": []}


def test_the_dead_letter_scores_are_read(tmp_path: Path) -> None:
    write(tmp_path, {**DOCUMENT, "dlq_rate": DLQ_RATE, "lap_anomalies": LAP_ANOMALIES})

    health = read_health(tmp_path)

    assert health is not None
    assert health.dlq_rate == DlqRate(max_zscore=8.2, spike=True)


@pytest.mark.parametrize(
    "extra",
    [{}, {"dlq_rate": None, "lap_anomalies": None}],
    ids=["before the scores existed", "not scored yet"],
)
def test_a_record_without_scores_is_still_read(tmp_path: Path, extra: dict[str, Any]) -> None:
    write(tmp_path, {**DOCUMENT, **extra})

    health = read_health(tmp_path)

    assert health is not None
    assert health.dlq_rate is None


@pytest.mark.parametrize(
    "rate",
    [[], {}, {**DLQ_RATE, "max_zscore": "high"}, {**DLQ_RATE, "spike": 1}],
    ids=["a list", "empty", "text score", "number for a flag"],
)
def test_a_malformed_score_makes_the_record_unusable(tmp_path: Path, rate: object) -> None:
    write(tmp_path, {**DOCUMENT, "dlq_rate": rate})

    assert read_health(tmp_path) is None
