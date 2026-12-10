from copy import deepcopy

import pytest

from vane_contracts.catalog import default_registry
from vane_contracts.domain.result import Valid, Violation, ViolationReason
from vane_contracts.streams.laps import LapV1

VALID_LAP: dict[str, object] = {
    "id": "11111111-1111-4111-8111-111111111111",
    "session_id": "22222222-2222-4222-8222-222222222222",
    "driver_id": "33333333-3333-4333-8333-333333333333",
    "lap_number": 12,
    "lap_time_ms": 91_234,
    "sector1_ms": 30_000,
    "sector2_ms": 31_000,
    "sector3_ms": 30_234,
    "position": 3,
    "created_at": "2026-12-10T10:00:00Z",
    "updated_at": "2026-12-10T10:00:01+00:00",
}


def _lap(**overrides: object) -> dict[str, object]:
    return {**deepcopy(VALID_LAP), **overrides}


def test_default_registry_serves_laps_v1() -> None:
    registry = default_registry()

    result = registry.validate("laps", VALID_LAP)

    assert registry.latest("laps") == 1
    assert isinstance(result, Valid)
    assert isinstance(result.record, LapV1)
    assert result.record.lap_time_ms == 91_234


def test_optional_fields_may_be_null() -> None:
    payload = _lap(sector1_ms=None, sector2_ms=None, sector3_ms=None, position=None)

    assert isinstance(default_registry().validate("laps", payload), Valid)


def test_missing_required_field_is_a_violation() -> None:
    payload = _lap()
    del payload["lap_time_ms"]

    result = default_registry().validate("laps", payload)

    assert isinstance(result, Violation)
    assert result.reason is ViolationReason.MISSING_FIELD


def test_naive_datetime_is_rejected() -> None:
    result = default_registry().validate("laps", _lap(created_at="2026-12-10T10:00:00"))

    assert isinstance(result, Violation)
    assert result.reason is ViolationReason.INVALID_VALUE
    assert "created_at" in result.detail


@pytest.mark.parametrize("lap_time", [0, -1])
def test_non_positive_lap_time_is_rejected(lap_time: int) -> None:
    result = default_registry().validate("laps", _lap(lap_time_ms=lap_time))

    assert isinstance(result, Violation)
    assert result.reason is ViolationReason.INVALID_VALUE
    assert "lap_time_ms" in result.detail


@pytest.mark.parametrize(
    ("field", "value"),
    [("lap_number", 0), ("position", 0), ("sector2_ms", 0), ("id", "not-a-uuid")],
)
def test_out_of_range_values_are_rejected(field: str, value: object) -> None:
    result = default_registry().validate("laps", _lap(**{field: value}))

    assert isinstance(result, Violation)
    assert result.reason is ViolationReason.INVALID_VALUE
