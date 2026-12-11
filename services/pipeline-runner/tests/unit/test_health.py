from datetime import UTC, datetime

import pytest

from vane_runner.domain.health import (
    Attempt,
    AttemptStatus,
    Health,
    Success,
    health_from_json,
    health_to_json,
    next_health,
)

T1 = datetime(2026, 12, 10, 10, 0, 0, tzinfo=UTC)
T2 = datetime(2026, 12, 10, 10, 1, 0, tzinfo=UTC)


def succeeded(run_id: str, at: datetime) -> Attempt:
    return Attempt(run_id, AttemptStatus.SUCCESS, at, None)


def failed(run_id: str, at: datetime, error: str = "boom") -> Attempt:
    return Attempt(run_id, AttemptStatus.FAILED, at, error)


def test_first_success_has_a_last_success_and_row_counts() -> None:
    health = next_health(None, succeeded("r1", T1), {"dim": 3}, {"bad_json": 2})

    assert health == Health(succeeded("r1", T1), Success("r1", T1), {"dim": 3}, {"bad_json": 2})


def test_first_failure_has_no_last_success() -> None:
    health = next_health(None, failed("r1", T1), None, {})

    assert health.last_success is None
    assert health.row_counts == {}
    assert health.last_attempt.error == "boom"


def test_a_failure_keeps_the_previous_success_and_row_counts() -> None:
    previous = next_health(None, succeeded("r1", T1), {"dim": 3}, {})

    health = next_health(previous, failed("r2", T2), None, {"x": 1})

    assert health.last_attempt == failed("r2", T2)
    assert health.last_success == Success("r1", T1)
    assert health.row_counts == {"dim": 3}
    assert health.dlq_counts == {"x": 1}


def test_a_later_success_replaces_the_previous_one() -> None:
    previous = next_health(None, succeeded("r1", T1), {"dim": 3}, {})

    health = next_health(previous, succeeded("r2", T2), {"dim": 4}, {})

    assert health.last_success == Success("r2", T2)
    assert health.row_counts == {"dim": 4}


def test_json_has_exactly_the_documented_shape() -> None:
    health = next_health(None, succeeded("r1", T1), {"dim": 3}, {"bad_json": 2})

    assert health_to_json(health) == {
        "last_attempt": {
            "run_id": "r1",
            "status": "success",
            "finished_at": "2026-12-10T10:00:00Z",
            "error": None,
        },
        "last_success": {"run_id": "r1", "finished_at": "2026-12-10T10:00:00Z"},
        "row_counts": {"dim": 3},
        "dlq_counts": {"bad_json": 2},
        "dlq_rate": None,
        "lap_anomalies": None,
    }


def test_json_of_a_first_failure_has_a_null_last_success() -> None:
    document = health_to_json(next_health(None, failed("r1", T1), None, {}))

    assert document["last_success"] is None
    assert document["last_attempt"]["status"] == "failed"


def test_json_round_trips() -> None:
    previous = next_health(None, succeeded("r1", T1), {"dim": 3}, {"a": 1})
    health = next_health(previous, failed("r2", T2, "tests failed"), None, {"a": 2})

    assert health_from_json(health_to_json(health)) == health


@pytest.mark.parametrize(
    "document",
    [
        None,
        [],
        {},
        {"last_attempt": {"run_id": "r"}, "last_success": None, "row_counts": {}, "dlq_counts": {}},
        {
            "last_attempt": {
                "run_id": "r",
                "status": "weird",
                "finished_at": "2026-12-10T10:00:00Z",
                "error": None,
            },
            "last_success": None,
            "row_counts": {},
            "dlq_counts": {},
        },
        {
            "last_attempt": {
                "run_id": "r",
                "status": "failed",
                "finished_at": "yesterday",
                "error": "x",
            },
            "last_success": None,
            "row_counts": {},
            "dlq_counts": {},
        },
    ],
)
def test_malformed_documents_are_rejected(document: object) -> None:
    with pytest.raises(ValueError, match="health"):
        health_from_json(document)
