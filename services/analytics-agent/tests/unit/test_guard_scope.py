import duckdb
import pytest
from sqlglot import exp

from vane_agent.domain.guard_parse import parse_single
from vane_agent.domain.guard_scope import visible_cte_names


def visible_at(sql: str, table_name: str, *, nested: bool | None = None) -> frozenset[str]:
    """Names visible to the reference called ``table_name``.

    Several references may share a name; ``nested`` picks the one inside a CTE
    or subquery (``True``) or the one in the outermost query (``False``).
    """
    found = [
        table
        for table in parse_single(sql).find_all(exp.Table)
        if table.name == table_name
        and nested in (None, table.find_ancestor(exp.CTE, exp.Subquery) is not None)
    ]
    assert len(found) == 1
    return visible_cte_names(found[0])


def test_a_statement_without_ctes_sees_none() -> None:
    assert visible_at("SELECT * FROM t", "t") == frozenset()


def test_the_main_body_sees_every_cte() -> None:
    sql = "WITH a AS (SELECT 1), b AS (SELECT 2) SELECT * FROM t"

    assert visible_at(sql, "t") == {"a", "b"}


def test_a_cte_sees_the_ones_defined_before_it_only() -> None:
    sql = "WITH a AS (SELECT * FROM t1), b AS (SELECT * FROM t2), c AS (SELECT 3) SELECT 1"

    assert visible_at(sql, "t1") == frozenset()
    assert visible_at(sql, "t2") == {"a"}


def test_a_cte_does_not_see_itself_unless_the_with_is_recursive() -> None:
    plain = "WITH r AS (SELECT * FROM t) SELECT * FROM r"
    recursive = "WITH RECURSIVE r AS (SELECT * FROM t) SELECT * FROM r"

    assert visible_at(plain, "t") == frozenset()
    assert visible_at(recursive, "t") == {"r"}


def test_names_are_compared_without_ascii_case() -> None:
    assert visible_at("WITH A AS (SELECT 1) SELECT * FROM t", "t") == {"a"}


def test_a_letter_that_only_unicode_lowercasing_maps_to_ascii_is_a_different_name() -> None:
    kelvin = "\u212a"

    assert visible_at(f"WITH {kelvin} AS (SELECT 1) SELECT * FROM t", "t") == {kelvin}


def test_subqueries_see_the_ctes_of_their_enclosing_query() -> None:
    sql = "WITH a AS (SELECT 1) SELECT * FROM (SELECT * FROM t) s WHERE x IN (SELECT y FROM u)"

    assert visible_at(sql, "t") == {"a"}
    assert visible_at(sql, "u") == {"a"}


def test_a_cte_declared_in_a_subquery_stays_inside_it() -> None:
    sql = "SELECT * FROM (WITH a AS (SELECT 1) SELECT * FROM t1), t2"

    assert visible_at(sql, "t1") == {"a"}
    assert visible_at(sql, "t2") == frozenset()


def test_a_cte_declared_inside_a_cte_is_not_visible_to_its_siblings_or_the_body() -> None:
    sql = "WITH a AS (WITH b AS (SELECT 1) SELECT * FROM t1) SELECT * FROM t2"

    assert visible_at(sql, "t1") == {"b"}
    assert visible_at(sql, "t2") == {"a"}


def test_set_operations_share_the_with_of_the_whole_statement() -> None:
    sql = "WITH a AS (SELECT 1) SELECT * FROM t1 UNION SELECT * FROM t2"

    assert visible_at(sql, "t1") == {"a"}
    assert visible_at(sql, "t2") == {"a"}


def test_the_scoping_rules_match_what_duckdb_does() -> None:
    engine = duckdb.connect()
    engine.execute("CREATE TABLE t (x INTEGER)")
    engine.execute("INSERT INTO t VALUES (1)")

    shadowing = "WITH t AS (SELECT x + 10 AS x FROM t) SELECT * FROM t"
    assert engine.execute(shadowing).fetchall() == [(11,)]
    assert "t" not in visible_at(shadowing, "t", nested=True)
    assert "t" in visible_at(shadowing, "t", nested=False)

    backward = "WITH a AS (SELECT 5 AS x), b AS (SELECT * FROM a) SELECT * FROM b"
    assert engine.execute(backward).fetchall() == [(5,)]
    assert "a" in visible_at(backward, "a")

    forward = "WITH a AS (SELECT * FROM b), b AS (SELECT 1 AS x) SELECT * FROM a"
    with pytest.raises(duckdb.CatalogException):
        engine.execute(forward)
    assert "b" not in visible_at(forward, "b")

    leaking = "SELECT * FROM (WITH a AS (SELECT 1 AS x) SELECT * FROM a), a"
    with pytest.raises(duckdb.CatalogException):
        engine.execute(leaking)
    assert "a" in visible_at(leaking, "a", nested=True)
    assert "a" not in visible_at(leaking, "a", nested=False)
