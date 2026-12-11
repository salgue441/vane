from collections.abc import Callable

import pytest

from vane_contracts.catalog import default_registry
from vane_contracts.domain.result import Valid, Violation, ViolationReason
from vane_contracts.streams.laps import LapV1

type Payload = dict[str, object]
type Build = Callable[..., Payload]
type Validate = Callable[[str, Payload], Valid | Violation]

NULLABLE = ["position", "lap_time_ms"]


def _violation(validate: Validate, payload: Payload) -> Violation:
    result = validate("laps", payload)
    assert isinstance(result, Violation)
    return result


def test_default_registry_serves_laps_v1(make_payload: Build) -> None:
    registry = default_registry()

    result = registry.validate("laps", make_payload("laps"))

    assert registry.latest("laps") == 1
    assert isinstance(result, Valid)
    assert isinstance(result.record, LapV1)
    assert result.record.lap_time_ms == 91_234


def test_laps_are_keyed_by_session_entry(make_payload: Build, validate: Validate) -> None:
    payload = make_payload("laps")
    del payload["session_entry_id"]

    assert _violation(validate, payload).reason is ViolationReason.MISSING_FIELD


@pytest.mark.parametrize("column", ["sector1_ms", "sector2_ms", "sector3_ms", "session_id"])
def test_retired_columns_are_unknown(make_payload: Build, validate: Validate, column: str) -> None:
    result = _violation(validate, make_payload("laps", **{column: 1}))

    assert result.reason is ViolationReason.UNKNOWN_FIELD


@pytest.mark.parametrize("column", NULLABLE)
def test_nullable_columns_accept_null(make_payload: Build, validate: Validate, column: str) -> None:
    assert isinstance(validate("laps", make_payload("laps", **{column: None})), Valid)


@pytest.mark.parametrize("column", NULLABLE)
def test_missing_nullable_column_is_a_violation(
    make_payload: Build, validate: Validate, column: str
) -> None:
    payload = make_payload("laps")
    del payload[column]

    assert _violation(validate, payload).reason is ViolationReason.MISSING_FIELD


def test_naive_datetime_is_rejected(make_payload: Build, validate: Validate) -> None:
    result = _violation(validate, make_payload("laps", created_at="2026-12-10T10:00:00"))

    assert result.reason is ViolationReason.INVALID_VALUE
    assert "created_at" in result.detail


@pytest.mark.parametrize("lap_time", [0, -1])
def test_non_positive_lap_time_is_rejected(
    make_payload: Build, validate: Validate, lap_time: int
) -> None:
    result = _violation(validate, make_payload("laps", lap_time_ms=lap_time))

    assert result.reason is ViolationReason.NON_POSITIVE_DURATION
    assert "lap_time_ms" in result.detail


@pytest.mark.parametrize(
    ("field", "value"),
    [("lap_number", 0), ("position", 0), ("id", "not-a-uuid"), ("is_deleted", None)],
)
def test_out_of_range_values_are_rejected(
    make_payload: Build, validate: Validate, field: str, value: object
) -> None:
    result = _violation(validate, make_payload("laps", **{field: value}))

    assert result.reason is ViolationReason.INVALID_VALUE
