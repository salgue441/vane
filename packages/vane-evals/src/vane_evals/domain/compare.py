"""Whether two query results say the same thing.

Results are compared by value. Column names are ignored: every expected column
has to be found in some column of the actual result, with the values on the
same rows; extra columns are accepted, because showing a driver's points next
to the name that was asked for is not wrong. The number of rows must be equal,
and their order matters only when the question asked for an order.
"""

import math
from collections.abc import Sequence
from datetime import date, datetime, time
from decimal import Decimal
from uuid import UUID

Row = Sequence[object]

ABSOLUTE_TOLERANCE = 0.01
"""Accepts an average rounded to two decimals."""

RELATIVE_TOLERANCE = 1e-6


def rows_match(expected: Sequence[Row], actual: Sequence[Row], *, ordered: bool) -> bool:
    """Whether ``actual`` holds the answer ``expected``.

    Args:
        expected: Rows of the reference query.
        actual: Rows of the query under test.
        ordered: Whether the rows must come in the same order.

    Returns:
        True when some choice of distinct columns of ``actual`` gives exactly
        the rows of ``expected``.

    """
    if len(expected) != len(actual):
        return False
    if not expected:
        return True
    wanted = [[_normal(value) for value in row] for row in expected]
    found = [[_normal(value) for value in row] for row in actual]
    candidates = [
        [
            index
            for index in range(len(found[0]))
            if _same_rows(_column(wanted, column), _column(found, index), ordered=ordered)
        ]
        for column in range(len(wanted[0]))
    ]
    return _assign(wanted, found, candidates, [], ordered=ordered)


def _assign(
    wanted: list[list[object]],
    found: list[list[object]],
    candidates: list[list[int]],
    chosen: list[int],
    *,
    ordered: bool,
) -> bool:
    """Try columns of ``found`` for each wanted column, checking whole rows as they grow."""
    if len(chosen) == len(candidates):
        return True
    for index in candidates[len(chosen)]:
        if index in chosen:
            continue
        columns = [*chosen, index]
        left = [row[: len(columns)] for row in wanted]
        right = [[row[i] for i in columns] for row in found]
        if _same_rows(left, right, ordered=ordered) and _assign(
            wanted, found, candidates, columns, ordered=ordered
        ):
            return True
    return False


def _column(rows: list[list[object]], index: int) -> list[list[object]]:
    return [[row[index]] for row in rows]


def _same_rows(left: list[list[object]], right: list[list[object]], *, ordered: bool) -> bool:
    if ordered:
        return all(_same_row(a, b) for a, b in zip(left, right, strict=True))
    unused = list(right)
    for row in left:
        for position, other in enumerate(unused):
            if _same_row(row, other):
                del unused[position]
                break
        else:
            return False
    return True


def _same_row(left: list[object], right: list[object]) -> bool:
    return all(_same_value(a, b) for a, b in zip(left, right, strict=True))


def _same_value(left: object, right: object) -> bool:
    if isinstance(left, float) and isinstance(right, float):
        return math.isclose(left, right, rel_tol=RELATIVE_TOLERANCE, abs_tol=ABSOLUTE_TOLERANCE)
    return type(left) is type(right) and left == right


def _normal(value: object) -> object:
    """Reduce a value to ``None``, a float or a folded string."""
    if value is None:
        return None
    if isinstance(value, bool | int | float | Decimal):
        return float(value)
    if isinstance(value, datetime) and value.time() == time(0):
        value = value.date()
    if isinstance(value, date | UUID):
        value = str(value)
    return str(value).strip().casefold()
