"""Each kind of bad source data is reported under its own reason."""

from typing import Any

import pytest

from vane_contracts.catalog import default_registry
from vane_contracts.domain.result import Violation, ViolationReason

STAMP = "2026-01-01T00:00:00Z"
ID = "00000000-0000-0000-0000-000000000001"
LAP: dict[str, Any] = {
    "id": ID,
    "source_ref": "lap-1",
    "created_at": STAMP,
    "updated_at": STAMP,
    "session_entry_id": ID,
    "lap_number": 1,
    "position": 1,
    "lap_time_ms": 90_000,
    "is_deleted": False,
}
ENTRY: dict[str, Any] = {
    "id": ID,
    "source_ref": "entry-1",
    "created_at": STAMP,
    "updated_at": STAMP,
    "session_id": ID,
    "driver_id": ID,
    "team_id": ID,
    "car_number": 1,
    "grid": 1,
    "position": 1,
    "is_classified": True,
    "status": "finished",
    "points": "25.00",
    "time_ms": 5_000_000,
    "laps_completed": 50,
    "fastest_lap_rank": 1,
    "is_final": True,
}


def _reason(stream: str, payload: dict[str, Any]) -> ViolationReason:
    result = default_registry().validate(stream, payload)
    assert isinstance(result, Violation)
    return result.reason


@pytest.mark.parametrize("value", [0, -1])
def test_a_lap_time_that_is_not_positive_is_a_non_positive_duration(value: int) -> None:
    assert _reason("laps", {**LAP, "lap_time_ms": value}) is ViolationReason.NON_POSITIVE_DURATION


@pytest.mark.parametrize("field", ["driver_id", "session_id"])
def test_a_null_reference_is_reported_as_such(field: str) -> None:
    assert _reason("session_entries", {**ENTRY, field: None}) is ViolationReason.NULL_REFERENCE


def test_a_malformed_reference_is_only_an_invalid_value() -> None:
    reason = _reason("session_entries", {**ENTRY, "driver_id": "nope"})
    assert reason is ViolationReason.INVALID_VALUE


def test_a_status_outside_the_vocabulary_is_an_unknown_value() -> None:
    reason = _reason("session_entries", {**ENTRY, "status": "teleported"})
    assert reason is ViolationReason.UNKNOWN_VALUE


def test_a_zero_that_is_not_a_duration_is_only_an_invalid_value() -> None:
    assert _reason("laps", {**LAP, "lap_number": 0}) is ViolationReason.INVALID_VALUE


def test_schema_drift_outranks_every_value_problem() -> None:
    payload = {**LAP, "lap_time_ms": -1, "extra": None}
    assert _reason("laps", payload) is ViolationReason.UNKNOWN_FIELD


def test_a_null_reference_outranks_other_value_problems() -> None:
    payload = {**ENTRY, "driver_id": None, "status": "teleported"}
    assert _reason("session_entries", payload) is ViolationReason.NULL_REFERENCE


def test_the_reason_values_are_stable() -> None:
    assert ViolationReason.NON_POSITIVE_DURATION.value == "non_positive_duration"
    assert ViolationReason.NULL_REFERENCE.value == "null_reference"
    assert ViolationReason.UNKNOWN_VALUE.value == "unknown_value"
