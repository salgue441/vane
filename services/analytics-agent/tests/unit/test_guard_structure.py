from collections.abc import Callable, Iterable

import pytest
from vane_agent.domain.guard_structure import (
    RuleContext,
    fits_complexity_budget,
    has_no_write_nodes,
    is_a_query,
    nests_only_queries,
    selects_something,
    uses_only_plain_clauses,
)

from vane_agent.domain.catalog import Catalog
from vane_agent.domain.guard_parse import parse_single
from vane_agent.domain.results import GuardViolation


def run(
    rule: Callable[..., Iterable[GuardViolation]], sql: str, catalog: Catalog, nodes: int = 500
) -> set[GuardViolation]:
    return set(rule(parse_single(sql), RuleContext(catalog, nodes)))


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 1",
        "SELECT * FROM dim_drivers",
        "FROM dim_drivers",
        "FROM dim_drivers SELECT code",
        "TABLE dim_drivers",
        "WITH a AS (SELECT 1) SELECT * FROM a",
        "SELECT 1 UNION SELECT 2",
        "SELECT 1 UNION ALL SELECT 2 EXCEPT SELECT 3",
        "SELECT 1 INTERSECT SELECT 1",
        "(SELECT 1)",
        "(SELECT 1) UNION (SELECT 2)",
    ],
)
def test_queries_are_queries(sql: str, catalog: Catalog) -> None:
    assert run(is_a_query, sql, catalog) == set()


@pytest.mark.parametrize(
    "sql",
    [
        "EXPLAIN SELECT 1",
        "EXPLAIN ANALYZE SELECT 1",
        "PREPARE p AS SELECT 1",
        "EXECUTE p",
        "CALL pragma_version()",
        "LOAD httpfs",
        "VACUUM",
        "RESET threads",
        "CHECKPOINT",
        "SHOW TABLES",
        "SHOW ALL TABLES",
        "DESCRIBE dim_drivers",
        "SUMMARIZE dim_drivers",
        "PIVOT dim_drivers ON code USING count(*)",
        "VALUES (1)",
    ],
)
def test_statements_that_are_not_selects_are_not_selects(sql: str, catalog: Catalog) -> None:
    assert run(is_a_query, sql, catalog) == {GuardViolation.NOT_A_SELECT}


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO t VALUES (1)",
        "UPDATE t SET a = 1",
        "DELETE FROM t",
        "DROP TABLE t",
        "CREATE TABLE t AS SELECT 1",
        "CREATE TEMP TABLE t AS SELECT 1",
        "CREATE VIEW v AS SELECT 1",
        "CREATE MACRO m(a) AS a + 1",
        "ALTER TABLE t ADD COLUMN x INT",
        "TRUNCATE t",
        "COPY (SELECT 1) TO 'x.csv'",
        "ATTACH 'x.db'",
        "DETACH x",
        "INSTALL httpfs",
        "PRAGMA database_list",
        "SET threads = 1",
        "SET VARIABLE x = 1",
        "USE x",
        "BEGIN",
        "COMMIT",
        "COMMENT ON TABLE t IS 'x'",
    ],
)
def test_writes_and_ddl_are_named_as_such_and_are_not_double_reported(
    sql: str, catalog: Catalog
) -> None:
    assert run(is_a_query, sql, catalog) == set()
    assert run(has_no_write_nodes, sql, catalog) == {GuardViolation.WRITE_OR_DDL}


@pytest.mark.parametrize(
    "sql",
    [
        "WITH a AS (DELETE FROM dim_drivers RETURNING *) SELECT * FROM a",
        "WITH a AS (INSERT INTO t VALUES (1) RETURNING *) SELECT * FROM a",
        "SELECT * INTO t FROM dim_drivers",
        "SELECT 1 INTO t",
        "SELECT * FROM (UPDATE t SET a = 1 RETURNING *)",
    ],
)
def test_a_write_hidden_inside_a_select_is_still_a_write(sql: str, catalog: Catalog) -> None:
    assert GuardViolation.WRITE_OR_DDL in run(has_no_write_nodes, sql, catalog)


def test_a_plain_select_has_no_write_nodes(catalog: Catalog) -> None:
    sql = "WITH a AS (SELECT code FROM dim_drivers) SELECT * FROM a WHERE code LIKE 'H%'"

    assert run(has_no_write_nodes, sql, catalog) == set()


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM (PIVOT dim_drivers ON code USING count(*))",
        "WITH a AS (PIVOT dim_drivers ON code USING count(*)) SELECT * FROM a",
        "SELECT * FROM (SUMMARIZE dim_drivers)",
        "SELECT * FROM (DESCRIBE dim_drivers)",
        "SELECT * FROM (SHOW TABLES)",
    ],
)
def test_only_queries_may_be_nested(sql: str, catalog: Catalog) -> None:
    assert run(nests_only_queries, sql, catalog) == {GuardViolation.NOT_A_SELECT}


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM (SELECT 1) s",
        "SELECT * FROM (VALUES (1), (2)) v(a)",
        "WITH a AS (SELECT 1 UNION SELECT 2) SELECT * FROM a",
        "WITH a AS (VALUES (1)) SELECT * FROM a",
        "SELECT (SELECT 1)",
        "SELECT * FROM dim_drivers WHERE id IN (SELECT driver_id FROM mart_race_results)",
        "SELECT * FROM ((SELECT 1))",
    ],
)
def test_queries_and_values_may_be_nested(sql: str, catalog: Catalog) -> None:
    assert run(nests_only_queries, sql, catalog) == set()


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM dim_drivers AT (VERSION => 1)",
        "SELECT * FROM dim_drivers FOR UPDATE",
    ],
)
def test_time_travel_and_locking_are_not_plain_clauses(sql: str, catalog: Catalog) -> None:
    assert run(uses_only_plain_clauses, sql, catalog) == {GuardViolation.NOT_A_SELECT}


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT DISTINCT code FROM dim_drivers WHERE id = 'd1' GROUP BY code HAVING count(*) > 0"
        " QUALIFY row_number() OVER () = 1 ORDER BY code LIMIT 5 OFFSET 1",
        "SELECT * FROM dim_drivers a JOIN mart_race_results b ON a.id = b.driver_id",
        "SELECT * FROM dim_drivers USING SAMPLE 10",
        "SELECT * FROM dim_drivers TABLESAMPLE 10%",
        "SELECT * FROM mart_race_results PIVOT (sum(points) FOR status IN ('finished'))",
        "SELECT 1 UNION SELECT 2 ORDER BY 1 LIMIT 3",
        "SELECT * FROM dim_drivers, LATERAL (SELECT 1)",
        "SELECT * EXCLUDE (id) FROM dim_drivers",
        "SELECT COLUMNS('c.*') FROM dim_drivers",
        "SELECT a, sum(b) OVER (PARTITION BY a ORDER BY b) FROM (SELECT 1 a, 2 b)",
    ],
)
def test_ordinary_analytics_clauses_are_plain(sql: str, catalog: Catalog) -> None:
    assert run(uses_only_plain_clauses, sql, catalog) == set()


def test_a_select_must_select_something(catalog: Catalog) -> None:
    assert run(selects_something, "SELECT", catalog) == {GuardViolation.NOT_A_SELECT}
    assert run(selects_something, "SELECT 1", catalog) == set()
    assert run(selects_something, "SELECT * FROM dim_drivers", catalog) == set()
    assert run(selects_something, "WITH a AS (SELECT) SELECT 1", catalog) == {
        GuardViolation.NOT_A_SELECT
    }


def test_the_node_budget_is_counted_over_the_whole_tree(catalog: Catalog) -> None:
    sql = "SELECT " + " + ".join(["1"] * 50)

    assert run(fits_complexity_budget, sql, catalog, nodes=500) == set()
    assert run(fits_complexity_budget, sql, catalog, nodes=60) == {GuardViolation.TOO_COMPLEX}


def test_the_node_budget_is_inclusive(catalog: Catalog) -> None:
    tree = parse_single("SELECT 1")
    size = sum(1 for _ in tree.walk())

    assert list(fits_complexity_budget(tree, RuleContext(catalog, size))) == []
    assert list(fits_complexity_budget(tree, RuleContext(catalog, size - 1))) == [
        GuardViolation.TOO_COMPLEX
    ]
