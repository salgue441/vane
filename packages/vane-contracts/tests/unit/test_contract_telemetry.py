"""The telemetry streams: plain messages with no operational columns."""

import pytest

from vane_contracts.catalog import default_registry
from vane_contracts.domain.result import Valid, Violation, ViolationReason

type Payload = dict[str, object]

_SESSION = "22222222-2222-4222-8222-222222222222"
_DRIVER = "33333333-3333-4333-8333-333333333333"

CAR: Payload = {
    "session_id": _SESSION,
    "driver_id": _DRIVER,
    "recorded_at": "2024-03-09T17:14:05.123000+00:00",
    "lap_number": 7,
    "speed_kph": 311,
    "rpm": 11250,
    "gear": 8,
    "throttle_pct": 100,
    "brake_pct": 0,
    "drs": 12,
}
POSITION: Payload = {
    "session_id": _SESSION,
    "driver_id": _DRIVER,
    "recorded_at": "2024-03-09T17:14:05.123000+00:00",
    "x": -5231,
    "y": 4600,
    "z": 83,
}


def _validate(stream: str, payload: Payload) -> Valid | Violation:
    return default_registry().validate(stream, payload)


@pytest.mark.parametrize(
    ("stream", "payload"), [("telemetry_car", CAR), ("telemetry_position", POSITION)]
)
def test_a_sample_passes_at_version_one(stream: str, payload: Payload) -> None:
    result = _validate(stream, payload)

    assert isinstance(result, Valid)
    assert result.version == 1


def test_a_sample_outside_any_lap_has_no_lap_number() -> None:
    assert isinstance(_validate("telemetry_car", CAR | {"lap_number": None}), Valid)


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("speed_kph", -1),
        ("speed_kph", 401),
        ("rpm", 20001),
        ("gear", 9),
        ("throttle_pct", 105),
        ("brake_pct", -1),
        ("drs", 15),
        ("lap_number", 0),
        ("recorded_at", "2024-03-09T17:14:05"),
        ("speed_kph", "311"),
    ],
)
def test_a_value_outside_physical_limits_is_rejected(column: str, value: object) -> None:
    result = _validate("telemetry_car", CAR | {column: value})

    assert isinstance(result, Violation)
    assert result.reason is ViolationReason.INVALID_VALUE
    assert column in result.detail


@pytest.mark.parametrize("column", ["session_id", "driver_id"])
def test_a_null_reference_is_reported_as_such(column: str) -> None:
    result = _validate("telemetry_position", POSITION | {column: None})

    assert isinstance(result, Violation)
    assert result.reason is ViolationReason.NULL_REFERENCE


def test_an_extra_field_is_drift() -> None:
    result = _validate("telemetry_car", CAR | {"surprise": 1})

    assert isinstance(result, Violation)
    assert result.reason is ViolationReason.UNKNOWN_FIELD
