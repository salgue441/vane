from collections.abc import Callable
from decimal import Decimal

import pytest

from vane_contracts.domain.result import Valid, Violation, ViolationReason
from vane_contracts.streams.session_entries import EntryStatus, SessionEntryV1

type Payload = dict[str, object]
type Build = Callable[..., Payload]
type Validate = Callable[[str, Payload], Valid | Violation]

NULLABLE = [
    "car_number",
    "grid",
    "position",
    "is_classified",
    "status",
    "points",
    "time_ms",
    "laps_completed",
    "fastest_lap_rank",
]
ENTRY_STATUSES = [
    "finished",
    "lapped",
    "accident",
    "retired",
    "disqualified",
    "did_not_start",
    "did_not_qualify",
    "did_not_prequalify",
]


def _violation(validate: Validate, payload: Payload) -> Violation:
    result = validate("session_entries", payload)
    assert isinstance(result, Violation)
    return result


def test_valid_entry_passes(make_payload: Build, validate: Validate) -> None:
    result = validate("session_entries", make_payload("session_entries"))

    assert isinstance(result, Valid)
    assert isinstance(result.record, SessionEntryV1)
    assert result.record.points == Decimal("25.00")
    assert result.record.status is EntryStatus.FINISHED


def test_entry_status_enum_has_exactly_the_source_statuses() -> None:
    assert [member.value for member in EntryStatus] == ENTRY_STATUSES


@pytest.mark.parametrize("status", ENTRY_STATUSES)
def test_every_status_is_accepted(make_payload: Build, validate: Validate, status: str) -> None:
    assert isinstance(
        validate("session_entries", make_payload("session_entries", status=status)), Valid
    )


def test_unknown_status_is_rejected(make_payload: Build, validate: Validate) -> None:
    result = _violation(validate, make_payload("session_entries", status="exploded"))

    assert result.reason is ViolationReason.UNKNOWN_VALUE
    assert "status" in result.detail


@pytest.mark.parametrize("column", NULLABLE)
def test_nullable_columns_accept_null(make_payload: Build, validate: Validate, column: str) -> None:
    payload = make_payload("session_entries", **{column: None})

    assert isinstance(validate("session_entries", payload), Valid)


@pytest.mark.parametrize("column", NULLABLE)
def test_missing_nullable_column_is_a_violation(
    make_payload: Build, validate: Validate, column: str
) -> None:
    payload = make_payload("session_entries")
    del payload[column]

    assert _violation(validate, payload).reason is ViolationReason.MISSING_FIELD


def test_non_nullable_flag_rejects_null(make_payload: Build, validate: Validate) -> None:
    result = _violation(validate, make_payload("session_entries", is_final=None))

    assert result.reason is ViolationReason.INVALID_VALUE


def test_unknown_column_is_a_violation(make_payload: Build, validate: Validate) -> None:
    result = _violation(validate, make_payload("session_entries", surprise=1))

    assert result.reason is ViolationReason.UNKNOWN_FIELD


def test_grid_zero_means_pit_lane_start(make_payload: Build, validate: Validate) -> None:
    assert isinstance(validate("session_entries", make_payload("session_entries", grid=0)), Valid)


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("grid", -1),
        ("car_number", -1),
        ("position", 0),
        ("fastest_lap_rank", 0),
        ("laps_completed", -1),
    ],
)
def test_out_of_range_values_are_rejected(
    make_payload: Build, validate: Validate, column: str, value: int
) -> None:
    result = _violation(validate, make_payload("session_entries", **{column: value}))

    assert result.reason is ViolationReason.INVALID_VALUE
    assert column in result.detail


@pytest.mark.parametrize("value", [0, -1])
def test_a_non_positive_race_time_is_a_non_positive_duration(
    make_payload: Build, validate: Validate, value: int
) -> None:
    result = _violation(validate, make_payload("session_entries", time_ms=value))

    assert result.reason is ViolationReason.NON_POSITIVE_DURATION
    assert "time_ms" in result.detail


def test_car_number_zero_is_a_real_number(make_payload: Build, validate: Validate) -> None:
    payload = make_payload("session_entries", car_number=0)

    assert isinstance(validate("session_entries", payload), Valid)


def test_zero_laps_completed_is_accepted(make_payload: Build, validate: Validate) -> None:
    payload = make_payload("session_entries", laps_completed=0)

    assert isinstance(validate("session_entries", payload), Valid)


@pytest.mark.parametrize("points", ["0.00", "25", "12.5", "9999.99"])
def test_points_accept_decimal_strings(
    make_payload: Build, validate: Validate, points: str
) -> None:
    result = validate("session_entries", make_payload("session_entries", points=points))

    assert isinstance(result, Valid)
    assert isinstance(result.record, SessionEntryV1)
    assert result.record.points == Decimal(points)


@pytest.mark.parametrize("points", ["-0.50", "25.555", "10000.00", "NaN", "abc", 25.0, 25.5])
def test_points_reject_invalid_values_and_json_floats(
    make_payload: Build, validate: Validate, points: object
) -> None:
    result = _violation(validate, make_payload("session_entries", points=points))

    assert result.reason is ViolationReason.INVALID_VALUE
    assert "points" in result.detail


def test_naive_datetime_is_rejected(make_payload: Build, validate: Validate) -> None:
    result = _violation(validate, make_payload("session_entries", updated_at="2026-12-10T10:00:00"))

    assert result.reason is ViolationReason.INVALID_VALUE


def test_points_reject_json_integers(make_payload: Build, validate: Validate) -> None:
    result = _violation(validate, make_payload("session_entries", points=25))

    assert result.reason is ViolationReason.INVALID_VALUE
    assert "points" in result.detail
