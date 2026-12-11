from collections.abc import Callable

import pytest

from vane_contracts.domain.result import Valid, Violation, ViolationReason
from vane_contracts.streams.pit_stops import PitStopV1

type Payload = dict[str, object]
type Build = Callable[..., Payload]
type Validate = Callable[[str, Payload], Valid | Violation]

NULLABLE = ["lap_number", "duration_ms", "local_time"]


def _violation(validate: Validate, payload: Payload) -> Violation:
    result = validate("pit_stops", payload)
    assert isinstance(result, Violation)
    return result


def test_valid_pit_stop_passes(make_payload: Build, validate: Validate) -> None:
    result = validate("pit_stops", make_payload("pit_stops"))

    assert isinstance(result, Valid)
    assert isinstance(result.record, PitStopV1)
    assert result.record.duration_ms == 22_500


@pytest.mark.parametrize("column", NULLABLE)
def test_nullable_columns_accept_null(make_payload: Build, validate: Validate, column: str) -> None:
    assert isinstance(validate("pit_stops", make_payload("pit_stops", **{column: None})), Valid)


@pytest.mark.parametrize("column", NULLABLE)
def test_missing_nullable_column_is_a_violation(
    make_payload: Build, validate: Validate, column: str
) -> None:
    payload = make_payload("pit_stops")
    del payload[column]

    assert _violation(validate, payload).reason is ViolationReason.MISSING_FIELD


def test_unknown_column_is_a_violation(make_payload: Build, validate: Validate) -> None:
    result = _violation(validate, make_payload("pit_stops", surprise=1))

    assert result.reason is ViolationReason.UNKNOWN_FIELD


@pytest.mark.parametrize("duration", [0, -1])
def test_non_positive_duration_is_rejected(
    make_payload: Build, validate: Validate, duration: int
) -> None:
    result = _violation(validate, make_payload("pit_stops", duration_ms=duration))

    assert result.reason is ViolationReason.NON_POSITIVE_DURATION
    assert "duration_ms" in result.detail


@pytest.mark.parametrize(("column", "value"), [("lap_number", 0), ("stop_number", 0)])
def test_counters_are_one_based(
    make_payload: Build, validate: Validate, column: str, value: int
) -> None:
    result = _violation(validate, make_payload("pit_stops", **{column: value}))

    assert result.reason is ViolationReason.INVALID_VALUE
    assert column in result.detail


def test_naive_datetime_is_rejected(make_payload: Build, validate: Validate) -> None:
    result = _violation(validate, make_payload("pit_stops", created_at="2026-12-10T10:00:00"))

    assert result.reason is ViolationReason.INVALID_VALUE
