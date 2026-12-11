from datetime import date
from decimal import Decimal

from vane_evals.domain.fingerprint import fingerprint


def test_rows_in_any_order_have_one_fingerprint() -> None:
    first = fingerprint([("a", 1), ("b", 2)], ordered=False)

    assert first == fingerprint([("b", 2), ("a", 1)], ordered=False)
    assert first != fingerprint([("a", 2), ("b", 1)], ordered=False)


def test_order_counts_when_the_case_asks_for_it() -> None:
    assert fingerprint([("a",), ("b",)], ordered=True) != fingerprint(
        [("b",), ("a",)], ordered=True
    )


def test_numbers_are_compared_by_value_not_type() -> None:
    assert fingerprint([(Decimal("2.00"), date(2023, 1, 1))], ordered=False) == fingerprint(
        [(2, "2023-01-01")], ordered=False
    )
