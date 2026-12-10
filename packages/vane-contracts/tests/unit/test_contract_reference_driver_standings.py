from collections.abc import Callable
from decimal import Decimal

import pytest

from vane_contracts.domain.result import Valid, Violation, ViolationReason
from vane_contracts.streams.reference_driver_standings import DriverStandingV1

type Payload = dict[str, object]
type Build = Callable[..., Payload]
type Validate = Callable[[str, Payload], Valid | Violation]

STREAM = "reference_driver_standings"


def _violation(validate: Validate, payload: Payload) -> Violation:
    result = validate(STREAM, payload)
    assert isinstance(result, Violation)
    return result


def test_valid_standing_passes(make_payload: Build, validate: Validate) -> None:
    result = validate(STREAM, make_payload(STREAM))

    assert isinstance(result, Valid)
    assert isinstance(result.record, DriverStandingV1)
    assert result.record.points == Decimal("437.50")


def test_position_accepts_null(make_payload: Build, validate: Validate) -> None:
    assert isinstance(validate(STREAM, make_payload(STREAM, position=None)), Valid)


def test_missing_position_is_a_violation(make_payload: Build, validate: Validate) -> None:
    payload = make_payload(STREAM)
    del payload["position"]

    assert _violation(validate, payload).reason is ViolationReason.MISSING_FIELD


def test_unknown_column_is_a_violation(make_payload: Build, validate: Validate) -> None:
    result = _violation(validate, make_payload(STREAM, surprise=1))

    assert result.reason is ViolationReason.UNKNOWN_FIELD


@pytest.mark.parametrize("column", ["season_id", "round_id", "driver_id"])
def test_foreign_keys_must_be_uuids(make_payload: Build, validate: Validate, column: str) -> None:
    result = _violation(validate, make_payload(STREAM, **{column: "not-a-uuid"}))

    assert result.reason is ViolationReason.INVALID_VALUE


@pytest.mark.parametrize("points", ["0.00", "99999.99"])
def test_points_accept_decimal_strings(
    make_payload: Build, validate: Validate, points: str
) -> None:
    assert isinstance(validate(STREAM, make_payload(STREAM, points=points)), Valid)


@pytest.mark.parametrize("points", ["-1.00", "1.234", "100000.00", 437.5])
def test_invalid_points_are_rejected(
    make_payload: Build, validate: Validate, points: object
) -> None:
    result = _violation(validate, make_payload(STREAM, points=points))

    assert result.reason is ViolationReason.INVALID_VALUE
    assert "points" in result.detail


@pytest.mark.parametrize(("column", "value"), [("position", 0), ("wins", -1)])
def test_out_of_range_values_are_rejected(
    make_payload: Build, validate: Validate, column: str, value: int
) -> None:
    result = _violation(validate, make_payload(STREAM, **{column: value}))

    assert result.reason is ViolationReason.INVALID_VALUE
    assert column in result.detail


def test_zero_wins_is_accepted(make_payload: Build, validate: Validate) -> None:
    assert isinstance(validate(STREAM, make_payload(STREAM, wins=0)), Valid)
