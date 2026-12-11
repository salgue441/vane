from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

import pytest

from vane_evals.domain.compare import rows_match

Rows = list[tuple[object, ...]]


def match(expected: Rows, actual: Rows, *, ordered: bool = False) -> bool:
    return rows_match(expected, actual, ordered=ordered)


def test_equal_rows_match() -> None:
    assert match([("Hamilton", 11)], [("Hamilton", 11)])


def test_row_order_does_not_matter_unless_asked_for() -> None:
    expected: Rows = [("a", 1), ("b", 2)]
    swapped: Rows = [("b", 2), ("a", 1)]

    assert match(expected, swapped)
    assert not match(expected, swapped, ordered=True)
    assert match(expected, expected, ordered=True)


def test_columns_are_matched_by_value_in_any_order() -> None:
    assert match([("Hamilton", 11), ("Bottas", 4)], [(4, "Bottas"), (11, "Hamilton")])


def test_extra_columns_are_accepted() -> None:
    assert match([("Hamilton",)], [("d1", "Hamilton", 11)])


def test_a_missing_column_is_not() -> None:
    assert not match([("Hamilton", 11)], [("Hamilton",)])


def test_values_must_stay_on_their_own_rows() -> None:
    assert not match([("a", 1), ("b", 2)], [("a", 2), ("b", 1)])


@pytest.mark.parametrize("actual", [[], [("Hamilton",), ("Bottas",)]])
def test_the_number_of_rows_must_be_the_same(actual: Rows) -> None:
    assert not match([("Hamilton",)], actual)


def test_duplicate_rows_count() -> None:
    assert not match([("a",), ("a",), ("b",)], [("a",), ("b",), ("b",)])


def test_no_rows_match_no_rows() -> None:
    assert match([], [])


@pytest.mark.parametrize(
    ("expected", "actual"),
    [
        (11, 11.0),
        (Decimal("454.00"), 454),
        (3.14159, 3.14),
        (92_345.5, 92_345.504),
        (True, 1),
        ("Hamilton", "  hamilton "),
        (date(2023, 7, 9), "2023-07-09"),
        (date(2023, 7, 9), datetime(2023, 7, 9)),
        (UUID(int=1), str(UUID(int=1))),
        (None, None),
    ],
)
def test_the_same_value_in_another_form_matches(expected: object, actual: object) -> None:
    assert match([(expected,)], [(actual,)])


@pytest.mark.parametrize(
    ("expected", "actual"),
    [
        (11, 12),
        (3.14159, 3.2),
        (2023, 2024),
        ("Hamilton", "Lewis Hamilton"),
        (11, "11"),
        (0, None),
        (None, 0),
        (date(2023, 7, 9), datetime(2023, 7, 9, 14, 0)),
        (float("nan"), 1.0),
    ],
)
def test_a_different_value_does_not(expected: object, actual: object) -> None:
    assert not match([(expected,)], [(actual,)])


def test_the_right_column_is_found_among_look_alikes() -> None:
    expected: Rows = [("a", 1, 2), ("b", 2, 1)]
    actual: Rows = [(2, 1, "a"), (1, 2, "b")]

    assert match(expected, actual)


def test_ordered_comparison_still_finds_the_columns() -> None:
    assert match([("a", 2), ("b", 1)], [(2, "a"), (1, "b")], ordered=True)
