import pytest
from sqlglot import exp
from vane_agent.domain.guard_limit import apply_limit, limits_are_plain_integers, outermost_query

from vane_agent.domain.catalog import Catalog
from vane_agent.domain.guard_parse import DIALECT, parse_single
from vane_agent.domain.guard_structure import RuleContext
from vane_agent.domain.results import GuardViolation


def limited(sql: str, default: int = 100, maximum: int = 1000) -> str:
    return apply_limit(parse_single(sql), default_limit=default, max_limit=maximum).sql(DIALECT)


def problems(sql: str, catalog: Catalog) -> tuple[GuardViolation, ...]:
    return tuple(limits_are_plain_integers(parse_single(sql), RuleContext(catalog, 1000)))


def test_a_missing_limit_gets_the_default() -> None:
    assert limited("SELECT * FROM dim_drivers") == "SELECT * FROM dim_drivers LIMIT 100"


def test_a_limit_under_the_maximum_is_kept() -> None:
    assert limited("SELECT * FROM dim_drivers LIMIT 5") == "SELECT * FROM dim_drivers LIMIT 5"


def test_a_limit_of_exactly_the_maximum_is_kept() -> None:
    assert limited("SELECT 1 LIMIT 1000") == "SELECT 1 LIMIT 1000"


def test_a_limit_over_the_maximum_is_capped() -> None:
    assert limited("SELECT 1 LIMIT 1001") == "SELECT 1 LIMIT 1000"
    assert limited("SELECT 1 LIMIT 99999999999999999999") == "SELECT 1 LIMIT 1000"


def test_a_zero_limit_is_kept() -> None:
    assert limited("SELECT 1 LIMIT 0") == "SELECT 1 LIMIT 0"


def test_an_offset_is_kept_and_a_limit_still_added() -> None:
    assert limited("SELECT 1 OFFSET 5") == "SELECT 1 LIMIT 100 OFFSET 5"


def test_order_by_stays_before_the_limit() -> None:
    assert limited("SELECT code FROM dim_drivers ORDER BY code") == (
        "SELECT code FROM dim_drivers ORDER BY code LIMIT 100"
    )


def test_a_set_operation_is_limited_as_a_whole() -> None:
    assert limited("SELECT 1 UNION SELECT 2") == "SELECT 1 UNION SELECT 2 LIMIT 100"
    assert limited("SELECT 1 UNION SELECT 2 LIMIT 5000") == "SELECT 1 UNION SELECT 2 LIMIT 1000"


def test_limits_inside_subqueries_and_ctes_are_not_the_outermost_limit() -> None:
    sql = "WITH a AS (SELECT * FROM dim_drivers LIMIT 3) SELECT * FROM a"

    assert limited(sql) == "WITH a AS (SELECT * FROM dim_drivers LIMIT 3) SELECT * FROM a LIMIT 100"


def test_parentheses_around_the_whole_query_are_unwrapped() -> None:
    assert limited("(SELECT 1)") == "SELECT 1 LIMIT 100"
    assert limited("((SELECT 1))") == "SELECT 1 LIMIT 100"
    assert limited("(SELECT 1 LIMIT 5000)") == "SELECT 1 LIMIT 1000"


def test_parentheses_that_carry_their_own_limit_are_limited_there() -> None:
    assert limited("(SELECT 1) LIMIT 5000") == "(SELECT 1) LIMIT 1000"
    assert limited("(SELECT 1) ORDER BY 1") == "(SELECT 1) ORDER BY 1 LIMIT 100"


def test_the_outermost_query_of_a_plain_select_is_itself() -> None:
    tree = parse_single("SELECT 1")

    assert outermost_query(tree) is tree


def test_the_outermost_query_looks_through_bare_parentheses() -> None:
    tree = parse_single("((SELECT 1))")

    assert isinstance(outermost_query(tree), exp.Select)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 1",
        "SELECT 1 LIMIT 5",
        "SELECT 1 LIMIT 5 OFFSET 2",
        "SELECT 1 LIMIT 0",
        "SELECT 1 LIMIT 99999999999999999999",
        "SELECT 1 OFFSET 2",
        "SELECT 1 UNION SELECT 2 LIMIT 3",
        "(SELECT 1) LIMIT 4",
        "SELECT * FROM (SELECT 1 LIMIT (SELECT 2)) s",
    ],
)
def test_integer_literal_limits_and_offsets_are_plain(sql: str, catalog: Catalog) -> None:
    assert problems(sql, catalog) == ()


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 1 LIMIT (SELECT 1)",
        "SELECT 1 LIMIT 1 + 1",
        "SELECT 1 LIMIT '5'",
        "SELECT 1 LIMIT -1",
        "SELECT 1 LIMIT 5.5",
        "SELECT 1 LIMIT 1e3",
        "SELECT 1 LIMIT x",
        "SELECT 1 LIMIT ?",
        "SELECT 1 LIMIT $1",
        "SELECT 1 LIMIT ALL",
        "SELECT 1 LIMIT 5%",
        "SELECT 1 LIMIT 10 PERCENT",
        "SELECT 1 FETCH FIRST 5 ROWS ONLY",
        "SELECT 1 LIMIT 5 OFFSET (SELECT 1)",
        "SELECT 1 LIMIT 5 OFFSET -1",
        "SELECT 1 UNION SELECT 2 LIMIT (SELECT 3)",
        "(SELECT 1) LIMIT (SELECT 3)",
    ],
)
def test_anything_else_as_a_limit_or_offset_is_invalid(sql: str, catalog: Catalog) -> None:
    assert problems(sql, catalog) == (GuardViolation.INVALID_LIMIT,)
