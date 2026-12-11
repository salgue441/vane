"""The operational tables that only OpenF1 fills."""

from collections.abc import Callable

import pytest

from vane_contracts.domain.result import Valid, Violation, ViolationReason

type Payload = dict[str, object]
type Build = Callable[..., Payload]
type Validate = Callable[[str, Payload], Valid | Violation]

NULLABLE = {
    "stints": ["compound", "lap_end", "tyre_age_at_start"],
    "race_control_messages": ["flag", "scope", "sector", "driver_number", "lap_number"],
    "weather_samples": [
        "air_temperature_c",
        "track_temperature_c",
        "humidity_pct",
        "pressure_mbar",
        "wind_direction_deg",
        "wind_speed_mps",
    ],
}


def _reason(validate: Validate, stream: str, payload: Payload) -> ViolationReason:
    result = validate(stream, payload)
    assert isinstance(result, Violation)
    return result.reason


@pytest.mark.parametrize(
    ("stream", "column"), [(s, c) for s, columns in NULLABLE.items() for c in columns]
)
def test_optional_columns_accept_null(
    make_payload: Build, validate: Validate, stream: str, column: str
) -> None:
    assert isinstance(validate(stream, make_payload(stream, **{column: None})), Valid)


@pytest.mark.parametrize(
    "compound", ["SOFT", "MEDIUM", "HARD", "INTERMEDIATE", "WET", "UNKNOWN", "TEST_UNKNOWN"]
)
def test_known_tyre_compounds_pass(make_payload: Build, validate: Validate, compound: str) -> None:
    assert isinstance(validate("stints", make_payload("stints", compound=compound)), Valid)


def test_an_unknown_tyre_compound_is_quarantined(make_payload: Build, validate: Validate) -> None:
    payload = make_payload("stints", compound="BUBBLEGUM")

    assert _reason(validate, "stints", payload) is ViolationReason.UNKNOWN_VALUE


@pytest.mark.parametrize(
    ("stream", "column"),
    [
        ("stints", "session_entry_id"),
        ("race_control_messages", "session_id"),
        ("weather_samples", "session_id"),
    ],
)
def test_a_null_reference_is_reported_as_such(
    make_payload: Build, validate: Validate, stream: str, column: str
) -> None:
    payload = make_payload(stream, **{column: None})

    assert _reason(validate, stream, payload) is ViolationReason.NULL_REFERENCE


@pytest.mark.parametrize(
    ("stream", "column", "value"),
    [
        ("stints", "lap_start", 0),
        ("stints", "stint_number", 0),
        ("race_control_messages", "message", ""),
        ("race_control_messages", "recorded_at", "2024-03-09T17:14:05"),
        ("weather_samples", "air_temperature_c", 25.8),
        ("weather_samples", "wind_direction_deg", 361),
    ],
)
def test_bad_values_are_rejected(
    make_payload: Build, validate: Validate, stream: str, column: str, value: object
) -> None:
    payload = make_payload(stream, **{column: value})

    assert _reason(validate, stream, payload) is ViolationReason.INVALID_VALUE
