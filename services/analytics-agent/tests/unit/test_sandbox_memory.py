"""Which ways of building a big value DuckDB's ``memory_limit`` sees, measured on the engine.

Every query here runs on a sandbox connection limited to 16 MB and builds a
value of about 40 MB. If the query succeeds, the engine allocated memory its
limit never saw, and only the guard stands in the way: those cases are named
``escapes``. If it fails with an out-of-memory error, the limit already covers
the vector and the guard need not. The values are kept small so the tests
stay cheap; the same queries scaled up use gigabytes.
"""

from collections.abc import Iterator
from itertools import pairwise

import duckdb
import pytest

from vane_agent.adapters.duckdb_sandbox import open_sandbox_connection
from vane_agent.domain.catalog import Catalog
from vane_agent.domain.guard import guard
from vane_agent.domain.results import Verdict
from vane_snapshots import SnapshotRef

LIMIT = "16MB"
BIG = 40_000_000
"""Bytes each query builds: two and a half times the limit."""


@pytest.fixture
def small(snapshot: SnapshotRef) -> Iterator[duckdb.DuckDBPyConnection]:
    connection = open_sandbox_connection(snapshot.database_path, memory_limit=LIMIT, threads=1)
    yield connection
    connection.close()


def doubling(levels: int) -> str:
    names = [f"a{level}" for level in range(levels + 1)]
    steps = ", ".join(f"{b} || {b} AS {a}" for b, a in pairwise(names))
    return f"SELECT length({names[-1]}) FROM (SELECT repeat('x', 10000) AS a0, {steps})"  # noqa: S608 - generated names


HUGE_VALUES = {
    "one repeat": "SELECT length(repeat('x', 40000000))",
    "nested repeat": "SELECT length(repeat(repeat('x', 4000), 10000))",
    "repeat of a cte column": (
        "WITH a AS (SELECT repeat('x', 4000) AS s) SELECT length(repeat(s, 10000)) FROM a"
    ),
    "replace": "SELECT length(replace(repeat('x', 6400), 'x', repeat('y', 6400)))",
    "regexp_replace": (
        "SELECT length(regexp_replace(repeat('x', 6400), 'x', repeat('y', 6400), 'g'))"
    ),
    "lpad width": "SELECT length(lpad('x', 40000000, 'y'))",
    "format nested width": "SELECT length(format('{:>{}}', 'x', 40000000))",
    "lateral alias doubling": doubling(12),
    "regexp_extract groups from a cast list": (
        "SELECT length(regexp_extract(repeat('z', 1000000), '"
        + "(" * 40
        + "(.*)"
        + ")" * 40
        + "', CAST('["
        + ",".join(f"g{n}" for n in range(41))
        + "]' AS VARCHAR[]))::VARCHAR)"
    ),
    "regexp_extract nested groups": (
        "SELECT length(regexp_extract(repeat('z', 1000000), '"
        + "(" * 40
        + "(.*)"
        + ")" * 40
        + "', ["
        + ", ".join(f"'g{n}'" for n in range(41))
        + "])::VARCHAR)"
    ),
}
HUGE_LISTS = {
    "scalar range": "SELECT len(range(3000000))",
    "list_resize": "SELECT len(list_resize([1], 3000000))",
}
WIDE_VECTORS = {
    "20 kB in every row": (
        "SELECT max(length(repeat('abcdefghij', 2000) || i)) FROM range(100000) t(i)"
    ),
    "a window string_agg through a function": (
        "SELECT max(length(upper(CASE WHEN i % 2 = 0 THEN s ELSE s END)))"
        " FROM (SELECT string_agg(i::VARCHAR, ',') OVER () AS s, i FROM range(10000) t(i))"
    ),
    "a scalar subquery string_agg through a function": (
        "SELECT max(length(upper(CASE WHEN i % 2 = 0 THEN"
        " (SELECT string_agg(j::VARCHAR, ',') FROM range(10000) u(j)) END)))"
        " FROM range(10000) t(i)"
    ),
    "a per-row slice of a window string_agg": (
        "SELECT max(length(s[i % 3 + 1:1000000]))"
        " FROM (SELECT string_agg(i::VARCHAR, ',') OVER () AS s, i FROM range(10000) t(i))"
    ),
    "a lambda that maps every element to a literal": (
        "SELECT max(len(list_transform(["
        + ", ".join(["''"] * 100)
        + "], lambda x: upper(CASE WHEN i >= 0 THEN '"
        + "y" * 200
        + "' END)))) * 200 FROM range(10000) t(i)"
    ),
}
VECTOR_SIZE = 2048
"""Rows DuckDB evaluates an expression for at once; their values live together."""
ESCAPES = HUGE_VALUES | HUGE_LISTS | WIDE_VECTORS


def built(small: duckdb.DuckDBPyConnection, sql: str) -> int:
    row = small.execute(sql).fetchone()
    assert row is not None
    return int(row[0])


@pytest.mark.parametrize("sql", HUGE_VALUES.values(), ids=HUGE_VALUES.keys())
def test_one_value_can_be_bigger_than_the_limit(sql: str, small: duckdb.DuckDBPyConnection) -> None:
    assert built(small, sql) >= BIG


@pytest.mark.parametrize("sql", HUGE_LISTS.values(), ids=HUGE_LISTS.keys())
def test_one_list_can_be_bigger_than_the_limit(sql: str, small: duckdb.DuckDBPyConnection) -> None:
    """Each element is a BIGINT, eight bytes at the very least: 24 MB against a 16 MB limit."""
    assert built(small, sql) * 8 >= 24_000_000


@pytest.mark.parametrize("sql", WIDE_VECTORS.values(), ids=WIDE_VECTORS.keys())
def test_values_of_a_vector_together_can_be_bigger_than_the_limit(
    sql: str, small: duckdb.DuckDBPyConnection
) -> None:
    """Why the guard budgets the width of a row, not just of one call."""
    assert built(small, sql) * VECTOR_SIZE >= BIG


@pytest.mark.parametrize("sql", ESCAPES.values(), ids=ESCAPES.keys())
def test_the_guard_refuses_every_escape(sql: str, catalog: Catalog) -> None:
    result = guard(sql, catalog, default_limit=100, max_limit=1000, max_nodes=2000)

    assert result.verdict is Verdict.REJECTED


COVERED = {
    "string_agg": "SELECT length(string_agg(repeat('x', 1000), '')) FROM range(40000)",
    "list aggregate": "SELECT len(list(i)) FROM range(10000000) t(i)",
    "recursive cte doubling": (
        "WITH RECURSIVE r(s) AS (SELECT repeat('x', 10000) UNION ALL"
        " SELECT s || s FROM r WHERE length(s) < 40000000) SELECT max(length(s)) FROM r"
    ),
    "sorting wide rows": (
        "SELECT count(*) FROM (SELECT lpad(i::VARCHAR, 1000, 'x') AS v FROM range(40000) t(i)"
        " ORDER BY v)"
    ),
    "a running-frame window string_agg": (
        "SELECT max(length(s)) FROM"
        " (SELECT string_agg(i::VARCHAR, ',') OVER (ORDER BY i) AS s FROM range(20000) t(i))"
    ),
    "a running-frame window list": (
        "SELECT max(len(l)) FROM (SELECT list(i) OVER (ORDER BY i) AS l FROM range(20000) t(i))"
    ),
    "a fixed-size array in every row": (
        "SELECT count(x) FROM (SELECT NULL::INTEGER[100000] AS x FROM range(10000))"
    ),
    "distinct wide rows": (
        "SELECT count(*) FROM (SELECT DISTINCT lpad(i::VARCHAR, 1000, 'x') FROM range(40000) t(i))"
    ),
}


@pytest.mark.parametrize("sql", COVERED.values(), ids=COVERED.keys())
def test_the_limit_covers_aggregates_sorts_and_recursion(
    sql: str, small: duckdb.DuckDBPyConnection
) -> None:
    with pytest.raises(duckdb.OutOfMemoryException):
        small.execute(sql).fetchall()


def test_a_huge_range_in_from_streams_in_constant_memory(small: duckdb.DuckDBPyConnection) -> None:
    """Rows of a table function are produced a vector at a time; only the timeout bounds it."""
    row = small.execute("SELECT max(i) FROM range(50000000) t(i)").fetchone()

    assert row == (49999999,)
