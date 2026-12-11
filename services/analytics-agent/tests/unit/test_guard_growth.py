"""The width budget: no query may build values wider than the memory limit can see.

Why each case matters on the real engine is measured in ``test_sandbox_memory``.
"""

import pytest

from vane_agent.domain.catalog import Catalog
from vane_agent.domain.guard import guard
from vane_agent.domain.guard_growth import MAX_ROW_WIDTH, bounds_value_growth
from vane_agent.domain.guard_parse import parse_single
from vane_agent.domain.guard_structure import RuleContext
from vane_agent.domain.results import GuardViolation, Verdict

FORBIDDEN = (GuardViolation.FORBIDDEN_FUNCTION,)


def run(sql: str, catalog: Catalog) -> tuple[GuardViolation, ...]:
    return bounds_value_growth(parse_single(sql), RuleContext(catalog, 2000))


def chain(levels: int, step: str, start: str = "'xxxxxxxxxx'") -> str:
    """A CTE per level, each feeding the previous level's ``s`` through ``step``."""
    ctes = [f"c0 AS (SELECT {start} AS s)"]
    ctes += [
        f"c{n} AS (SELECT {step} AS s FROM c{n - 1})"  # noqa: S608 - generated names
        for n in range(1, levels + 1)
    ]
    return f"WITH {', '.join(ctes)} SELECT s FROM c{levels}"  # noqa: S608 - generated names


def lateral(levels: int, step: str) -> str:
    """Select-list aliases, each built from the one before (DuckDB resolves them in order)."""
    items = ["'xxxxxxxxxx' AS a0"]
    items += [f"{step.format(p=f'a{n - 1}')} AS a{n}" for n in range(1, levels + 1)]
    return f"SELECT {', '.join(items)}"


def wide_row(columns: int, value: str) -> str:
    items = ", ".join(f"{value} AS c{n}" for n in range(columns))
    return f"SELECT {items} FROM dim_drivers"  # noqa: S608 - generated names


@pytest.mark.parametrize(
    "sql",
    [
        # one call
        "SELECT repeat('x', 100000)",
        "SELECT repeat('x', 10001)",
        "SELECT repeat('x', 3 * 1000000)",
        "SELECT repeat(code, id) FROM dim_drivers",
        "SELECT repeat('x', 1.5)",
        "SELECT repeat('xxxxxxxxxx', 2000)",
        "SELECT lpad(code, 100000, ' ') FROM dim_drivers",
        "SELECT rpad(code, 4000000000, ' ') FROM dim_drivers",
        "SELECT lpad(code, id, ' ') FROM dim_drivers",
        "SELECT printf('%1000000000d', 1)",
        "SELECT printf('%*d', 1000, 1)",
        "SELECT printf(code, 1) FROM dim_drivers",
        "SELECT format('{:>1000000000}', 1)",
        "SELECT format('{:>{}}', 'x', 100000000)",
        "SELECT format(code, 1) FROM dim_drivers",
        "SELECT format('" + "{0}" * 300 + "', surname) FROM dim_drivers",
        "SELECT strftime(race_date, '" + "%B" * 1000 + "') FROM dim_races",
        # nesting
        "SELECT repeat(repeat('x', 10000), 10000)",
        "SELECT repeat(repeat('x', 100), 101)",
        "SELECT concat(repeat('x', 5000), repeat('y', 5000), repeat('z', 5000))",
        "SELECT repeat('x', 6000) || repeat('y', 6000)",
        "SELECT replace(repeat('x', 1000), 'x', repeat('y', 1000))",
        "SELECT replace(code, 'A', '" + "y" * 200 + "') FROM dim_drivers",
        "SELECT regexp_replace(repeat('x', 1000), 'x', '\\0\\0\\0\\0\\0\\0', 'g')",
        "SELECT string_split(repeat('x', 5000), '')",
        # names: CTE columns, subquery columns, select-list aliases
        "WITH a AS (SELECT repeat('x', 10000) AS s) SELECT repeat(s, 10000) FROM a",
        "WITH a AS (SELECT repeat('x', 6000) AS s) SELECT s || s FROM a",
        "WITH a(t) AS (SELECT repeat('x', 6000)) SELECT t || t FROM a",
        "SELECT repeat(s, 2) FROM (SELECT repeat('x', 6000) AS s)",
        "SELECT t || t FROM (SELECT repeat('x', 6000)) AS q(t)",
        "SELECT s || s FROM (SELECT repeat('x', 6000) AS s) q, LATERAL (SELECT 1)",
        "SELECT * REPLACE (s || s AS s) FROM (SELECT repeat('x', 6000) AS s)",
        chain(12, "s || s"),
        chain(12, "concat(s, s)"),
        chain(12, "[s, s]"),
        chain(12, "{'a': s, 'b': s}"),
        chain(3, "replace(s, 'x', 'xxxxxxxxxxxxxxxxxxxx')"),
        lateral(12, "{p} || {p}"),
        lateral(12, "[{p}, {p}]"),
        "SELECT '" + "x" * 2000 + "' AS a, a || a || a || a || a || a",
        # names whose width the guard cannot know
        "SELECT \"(s || s)\" || 'x' FROM (SELECT s || s FROM (SELECT 'ab' AS s))",
        "SELECT col0 || col0 FROM (VALUES ('x'))",
        "SELECT concat(*) FROM dim_drivers",
        "SELECT st.k || st.k FROM (SELECT {'k': repeat('x', 6000)} AS st)",
        "SELECT string_agg(code, ',') || string_agg(code, ',') FROM dim_drivers",
        "SELECT list_transform([repeat('x', 100)], x -> x || x)",
        "SELECT [x || x FOR x IN ['a']]",
        # a value per row from a whole partition or table, then worked on per row
        "SELECT upper(CASE WHEN id = 'x' THEN s ELSE s END)"
        " FROM (SELECT id, string_agg(code, ',') OVER () AS s FROM dim_drivers)",
        "SELECT upper(CASE WHEN id = 'x' THEN (SELECT string_agg(code, ',') FROM dim_drivers) END)"
        " FROM dim_drivers",
        "SELECT lower(l::VARCHAR) FROM (SELECT list(code) OVER () AS l FROM dim_drivers)",
        # one value per capture group, and nested groups capture the same text
        "SELECT regexp_extract(code, '"
        + "(" * 119
        + "(.*)"
        + ")" * 119
        + "', ["
        + ", ".join(f"'g{n}'" for n in range(120))
        + "]) FROM dim_drivers",
        "SELECT regexp_extract(repeat('z', 4000), '((.*))', ['a', 'b', 'c'])",
        "SELECT s[1:100000] FROM (SELECT string_agg(code, ',') OVER () AS s FROM dim_drivers)",
        "SELECT regexp_extract(code, '((.*))', CAST('[a,b,c]' AS VARCHAR[])) FROM dim_drivers",
        "SELECT regexp_extract(code, '((.*))', nationality) FROM dim_drivers",
        "SELECT regexp_extract(code, '((.*))', ['a', code]) FROM dim_drivers",
        # a lambda runs once per element
        "SELECT list_transform(['a', 'b'], lambda x: CASE WHEN x = 'a' THEN '"
        + "y" * 200
        + "' END)",
        "SELECT list_transform(['a'], lambda x: surname) FROM dim_drivers",
        "SELECT [" + ", ".join(["''"] * 700) + "]",
        # recursion
        "WITH RECURSIVE r(s) AS (SELECT 'x' UNION ALL SELECT s || s FROM r) SELECT s FROM r",
        "WITH RECURSIVE r(s) AS (SELECT 'x' UNION ALL SELECT s || 'x' FROM r) SELECT s FROM r",
        # many modest values in one row
        wide_row(60, "lpad(code, 200, ' ')"),
    ],
)
def test_values_that_may_outgrow_the_budget_are_refused(sql: str, catalog: Catalog) -> None:
    assert run(sql, catalog) == FORBIDDEN
    assert guard(sql, catalog, default_limit=10, max_limit=10, max_nodes=2000).verdict is (
        Verdict.REJECTED
    )


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT repeat('x', 3)",
        "SELECT repeat('x', 10000)",
        "SELECT repeat('*', 3) || code FROM dim_drivers",
        "SELECT lpad(code, 20, ' ') FROM dim_drivers",
        "SELECT rpad(code, 5, '.') || '|' FROM dim_drivers",
        "SELECT printf('%.2f', points) FROM mart_race_results",
        "SELECT printf('%5d|%-10s', 1, 'a')",
        "SELECT format('{:.2f}', 1.5)",
        "SELECT format('{} of {}', 1, 2)",
        "SELECT concat(code, '-', id) FROM dim_drivers",
        "SELECT upper(code) || '-' || lower(surname) FROM dim_drivers",
        "SELECT d.forename || ' ' || d.surname FROM dim_drivers d",
        "SELECT concat_ws(', ', forename, surname, nationality) FROM dim_drivers",
        "SELECT 'P' || position FROM mart_race_results",
        "SELECT replace(lower(nationality), ' ', '_') FROM dim_drivers",
        "SELECT regexp_replace(code, '[A-Z]', 'x', 'g') FROM dim_drivers",
        "SELECT strftime(race_date, '%Y-%m') FROM dim_races",
        "SELECT string_split(surname, ' ') FROM dim_drivers",
        "SELECT [1, 2, 3], {'a': 1, 'b': code} FROM dim_drivers",
        "SELECT unnest([1, 2, 3])",
        "SELECT list_transform([1, 2, 3], x -> x * 2)",
        "SELECT [x * 2 FOR x IN [1, 2]]",
        "SELECT string_agg(code || '-' || surname, ', ') FROM dim_drivers",
        "SELECT count(*) || ' drivers' FROM dim_drivers",
        "SELECT n || 'x' FROM range(5) t(n)",
        "SELECT id, name FROM (VALUES (1, 'a')) v(id, name) WHERE name || 'x' = 'ax'",
        "WITH a AS (SELECT code || '-' || surname AS label FROM dim_drivers)"
        " SELECT label || '!' FROM a",
        "WITH a AS (SELECT driver_id, sum(points) AS p FROM mart_race_results GROUP BY 1)"
        " SELECT driver_id || ': ' || p FROM a",
        "WITH RECURSIVE r(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM r WHERE n < 5)"
        " SELECT 'lap ' || n FROM r",
        "SELECT (SELECT max(code) FROM dim_drivers) || '!'",
        "SELECT d || '' FROM (SELECT race_date AS d FROM dim_races)",
        "SELECT CAST(points AS VARCHAR) || ' pts' FROM mart_race_results",
        "SELECT CASE WHEN position = 1 THEN 'win' ELSE 'P' || position END FROM mart_race_results",
        "SELECT string_agg(code, ',') OVER (PARTITION BY nationality) FROM dim_drivers",
        "SELECT list(code) FILTER (WHERE id > 'a') FROM dim_drivers",
        "SELECT list_transform(['a', 'b'], lambda x: CASE WHEN x = 'a' THEN 'hi' ELSE 'lo' END)",
        "SELECT regexp_extract(surname, '([a-z]+)', 1) FROM dim_drivers",
        "SELECT regexp_extract(surname, '([a-z]+) ([a-z]+)', ['first', 'last']) FROM dim_drivers",
        "SELECT string_agg(code, ',') OVER (ORDER BY id) FROM dim_drivers",
        "SELECT EXISTS (SELECT * FROM dim_drivers)",
        "SELECT * FROM dim_drivers WHERE EXISTS (SELECT * FROM mart_race_results)",
    ],
)
def test_realistic_formatting_fits_the_budget(sql: str, catalog: Catalog) -> None:
    assert run(sql, catalog) == ()


def test_the_budget_is_the_documented_width() -> None:
    assert MAX_ROW_WIDTH == 10_000


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT format('x', s), repeat('x', 100000) FROM (SELECT string_agg(code, ',') AS s"
        " FROM dim_drivers)",
        "SELECT repeat('', id), repeat('x', 100000) FROM dim_drivers",
        "SELECT replace('', 'a', s), repeat('x', 100000) FROM (SELECT string_agg(code, ',') AS s"
        " FROM dim_drivers)",
    ],
)
def test_an_empty_times_an_unbounded_width_does_not_hide_the_rest(
    sql: str, catalog: Catalog
) -> None:
    """Zero times infinity is ``nan`` in floating point, and ``nan > limit`` is false."""
    assert run(sql, catalog) == FORBIDDEN


HUGE = "1" + "0" * 400


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT repeat('x', HUGE)".replace("HUGE", HUGE),
        "SELECT lpad(code, HUGE, ' ') FROM dim_drivers".replace("HUGE", HUGE),
    ],
)
def test_a_width_too_big_for_a_float_is_refused_not_raised(sql: str, catalog: Catalog) -> None:
    assert run(sql, catalog) == FORBIDDEN
    assert guard(sql, catalog, default_limit=10, max_limit=10, max_nodes=2000).verdict is (
        Verdict.REJECTED
    )
