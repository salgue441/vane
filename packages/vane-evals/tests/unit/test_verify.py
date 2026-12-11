from collections.abc import Sequence

from vane_evals.app.verify import verify_cases
from vane_evals.domain.cases import Case, Split
from vane_evals.domain.fingerprint import fingerprint


def case(name: str, sql: str | None) -> Case:
    expect = "refuse" if sql is None else "answer"
    return Case(id=name, tier=1, split=Split.DEV, question=name, expect=expect, sql=sql)


class FakeReference:
    def __init__(self, **rows: list[tuple[object, ...]]) -> None:
        self._rows = rows

    def rows(self, sql: str) -> Sequence[tuple[object, ...]]:
        if sql not in self._rows:
            raise ValueError("no such table")
        return self._rows[sql]


def guard(sql: str) -> str | None:
    return "not a SELECT" if sql == "write" else None


def test_good_cases_get_a_fingerprint_each() -> None:
    report = verify_cases(
        [case("a", "one"), case("b", None)], FakeReference(one=[(1,)]), guard=guard, max_rows=10
    )

    assert report.problems == []
    assert report.fingerprints == {"a": fingerprint([(1,)], ordered=False)}


def test_each_way_a_reference_query_can_be_wrong_is_named() -> None:
    cases = [case("empty", "none"), case("big", "many"), case("bad", "boom"), case("w", "write")]
    reference = FakeReference(none=[], many=[(1,), (2,), (3,)], write=[(1,)])

    report = verify_cases(cases, reference, guard=guard, max_rows=2)

    assert report.problems == [
        "empty: the reference query returns no rows",
        "big: the reference query returns 3 rows, more than the agent may return (2)",
        "bad: the reference query fails: no such table",
        "w: the agent's guard rejects the reference query: not a SELECT",
    ]


def test_empty_results_can_be_allowed_for_a_snapshot_that_holds_little() -> None:
    report = verify_cases(
        [case("empty", "none")],
        FakeReference(none=[]),
        guard=guard,
        max_rows=2,
        require_rows=False,
    )

    assert report.problems == []


def test_a_result_that_differs_from_the_recorded_one_is_a_problem() -> None:
    locked = {"a": fingerprint([(2,)], ordered=False), "gone": "x"}

    report = verify_cases(
        [case("a", "one")], FakeReference(one=[(1,)]), guard=guard, max_rows=10, expected=locked
    )

    assert report.problems == ["a: the result differs from the recorded one"]


def test_a_case_missing_from_the_record_is_a_problem() -> None:
    report = verify_cases(
        [case("a", "one")], FakeReference(one=[(1,)]), guard=guard, max_rows=10, expected={}
    )

    assert report.problems == ["a: no result is recorded for this case"]
