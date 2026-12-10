from collections.abc import Callable
from datetime import date

import pytest

from vane_contracts.domain.result import Valid, Violation, ViolationReason
from vane_contracts.streams.drivers import DriverV1

type Payload = dict[str, object]
type Build = Callable[..., Payload]
type Validate = Callable[[str, Payload], Valid | Violation]

NULLABLE = ["abbreviation", "nationality", "permanent_number", "date_of_birth"]


def test_valid_driver_passes(make_payload: Build, validate: Validate) -> None:
    result = validate("drivers", make_payload("drivers"))

    assert isinstance(result, Valid)
    assert isinstance(result.record, DriverV1)
    assert result.record.date_of_birth == date(1985, 1, 7)


@pytest.mark.parametrize("column", NULLABLE)
def test_nullable_columns_accept_null(make_payload: Build, validate: Validate, column: str) -> None:
    assert isinstance(validate("drivers", make_payload("drivers", **{column: None})), Valid)


@pytest.mark.parametrize("column", NULLABLE)
def test_missing_nullable_column_is_a_violation(
    make_payload: Build, validate: Validate, column: str
) -> None:
    payload = make_payload("drivers")
    del payload[column]

    result = validate("drivers", payload)

    assert isinstance(result, Violation)
    assert result.reason is ViolationReason.MISSING_FIELD


def test_unknown_column_is_a_violation(make_payload: Build, validate: Validate) -> None:
    result = validate("drivers", make_payload("drivers", surprise=1))

    assert isinstance(result, Violation)
    assert result.reason is ViolationReason.UNKNOWN_FIELD


@pytest.mark.parametrize("number", [0, -1])
def test_permanent_number_must_be_positive(
    make_payload: Build, validate: Validate, number: int
) -> None:
    result = validate("drivers", make_payload("drivers", permanent_number=number))

    assert isinstance(result, Violation)
    assert result.reason is ViolationReason.INVALID_VALUE


@pytest.mark.parametrize("value", ["1985-13-01", "not a date", 5])
def test_date_of_birth_must_be_a_date(
    make_payload: Build, validate: Validate, value: object
) -> None:
    result = validate("drivers", make_payload("drivers", date_of_birth=value))

    assert isinstance(result, Violation)
    assert result.reason is ViolationReason.INVALID_VALUE
