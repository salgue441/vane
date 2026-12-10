from collections.abc import Callable

import pytest
from vane_contracts.streams.seasons import SeasonV1

from vane_contracts.domain.result import Valid, Violation, ViolationReason

type Payload = dict[str, object]
type Build = Callable[..., Payload]
type Validate = Callable[[str, Payload], Valid | Violation]


def test_valid_season_passes(make_payload: Build, validate: Validate) -> None:
    result = validate("seasons", make_payload("seasons"))

    assert isinstance(result, Valid)
    assert isinstance(result.record, SeasonV1)
    assert result.record.year == 2024


@pytest.mark.parametrize("year", [1950, 2100])
def test_year_bounds_are_inclusive(make_payload: Build, validate: Validate, year: int) -> None:
    assert isinstance(validate("seasons", make_payload("seasons", year=year)), Valid)


@pytest.mark.parametrize("year", [1949, 2101, 0, -2024])
def test_year_outside_bounds_is_rejected(
    make_payload: Build, validate: Validate, year: int
) -> None:
    result = validate("seasons", make_payload("seasons", year=year))

    assert isinstance(result, Violation)
    assert result.reason is ViolationReason.INVALID_VALUE


def test_missing_year_is_a_violation(make_payload: Build, validate: Validate) -> None:
    payload = make_payload("seasons")
    del payload["year"]

    result = validate("seasons", payload)

    assert isinstance(result, Violation)
    assert result.reason is ViolationReason.MISSING_FIELD


def test_unknown_column_is_a_violation(make_payload: Build, validate: Validate) -> None:
    result = validate("seasons", make_payload("seasons", surprise=1))

    assert isinstance(result, Violation)
    assert result.reason is ViolationReason.UNKNOWN_FIELD
