from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from vane_replayer.domain import parse


@pytest.mark.parametrize(("text", "expected"), [("t", True), ("f", False)])
def test_parse_bool(text: str, expected: bool) -> None:
    assert parse.parse_bool(text) is expected


def test_parse_bool_rejects_other_text() -> None:
    with pytest.raises(ValueError, match="boolean"):
        parse.parse_bool("yes")


@pytest.mark.parametrize(("text", "expected"), [("t", True), ("f", False), ("", None)])
def test_parse_optional_bool(text: str, expected: bool | None) -> None:
    assert parse.parse_optional_bool(text) is expected


@pytest.mark.parametrize(("text", "expected"), [("12", 12), ("", None)])
def test_parse_optional_int(text: str, expected: int | None) -> None:
    assert parse.parse_optional_int(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("00:01:16.29", 76_290),
        ("00:01:17.554", 77_554),
        ("02:13:23.6", 8_003_600),
        ("00:00:24", 24_000),
        ("00:00:00.0005", 1),
        ("00:00:00.0004", 0),
        ("", None),
    ],
)
def test_parse_duration_ms(text: str, expected: int | None) -> None:
    assert parse.parse_duration_ms(text) == expected


@pytest.mark.parametrize("text", ["1:16.29", "garbage", "-00:00:01", "00:61:00"])
def test_parse_duration_rejects_malformed_text(text: str) -> None:
    with pytest.raises(ValueError, match="duration"):
        parse.parse_duration_ms(text)


def test_parse_optional_decimal_keeps_exact_value() -> None:
    assert parse.parse_optional_decimal("8.14") == Decimal("8.14")
    assert parse.parse_optional_decimal("") is None


def test_parse_optional_date() -> None:
    assert parse.parse_optional_date("1906-10-30") == date(1906, 10, 30)
    assert parse.parse_optional_date("") is None


def test_parse_optional_timestamp_is_timezone_aware() -> None:
    assert parse.parse_optional_timestamp("1950-05-13 00:00:00+00:00") == datetime(
        1950, 5, 13, tzinfo=UTC
    )
    assert parse.parse_optional_timestamp("") is None


def test_parse_optional_timestamp_rejects_naive_values() -> None:
    with pytest.raises(ValueError, match="timezone"):
        parse.parse_optional_timestamp("2024-04-19 03:30:00")


def test_optional_text_maps_empty_to_none() -> None:
    assert parse.optional_text("") is None
    assert parse.optional_text("x") == "x"
