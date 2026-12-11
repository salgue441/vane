from collections.abc import Callable, Iterable

import pytest
from sqlglot import exp
from vane_agent.domain.guard_tables import (
    qualifies_tables_only_as_main,
    reads_only_catalog_tables,
    uses_only_allowed_table_functions,
    uses_plain_sources,
)

from vane_agent.domain.catalog import Catalog
from vane_agent.domain.guard_parse import parse_single
from vane_agent.domain.guard_structure import RuleContext
from vane_agent.domain.results import GuardViolation

Rule = Callable[[exp.Expr, RuleContext], Iterable[GuardViolation]]


def run(rule: Rule, sql: str, catalog: Catalog) -> set[GuardViolation]:
    return set(rule(parse_single(sql), RuleContext(catalog, 1000)))


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM dim_drivers",
        "SELECT * FROM DIM_DRIVERS",
        'SELECT * FROM "dim_drivers"',
        "SELECT * FROM 'dim_drivers'",
        "SELECT * FROM main.dim_drivers",
        "SELECT * FROM MAIN.dim_drivers d",
        "SELECT * FROM dim_drivers AS d JOIN mart_race_results r ON r.driver_id = d.id",
        "SELECT * FROM dim_drivers d, dim_races r",
        "SELECT * FROM (SELECT * FROM dim_drivers) s",
        "SELECT * FROM dim_drivers WHERE id IN (SELECT driver_id FROM mart_race_results)",
        "SELECT (SELECT max(points) FROM mart_race_results)",
        "WITH a AS (SELECT * FROM dim_drivers) SELECT * FROM a",
        "WITH a AS (SELECT 1 AS x), b AS (SELECT * FROM a) SELECT * FROM b",
        "WITH RECURSIVE r AS (SELECT 1 AS n UNION ALL SELECT n + 1 FROM r WHERE n < 3)"
        " SELECT * FROM r",
        "WITH dim_drivers AS (SELECT 1 AS x) SELECT * FROM dim_drivers",
        "SELECT * FROM dim_drivers UNION SELECT * FROM dim_drivers",
        "FROM dim_drivers",
        "SELECT * FROM range(3)",
        "SELECT 1",
    ],
)
def test_tables_of_the_catalog_and_visible_ctes_are_readable(sql: str, catalog: Catalog) -> None:
    assert run(reads_only_catalog_tables, sql, catalog) == set()
    assert run(qualifies_tables_only_as_main, sql, catalog) == set()


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM nope",
        "SELECT * FROM stg_drivers",
        "SELECT * FROM duckdb_tables",
        "SELECT * FROM pg_tables",
        "SELECT * FROM sqlite_master",
        "SELECT * FROM dim_drivers_2",
        'SELECT * FROM "dim_drivers "',
        "SELECT * FROM dim_d\u0440ivers",
        "SELECT * FROM \uff44im_drivers",
        "SELECT * FROM main.nope",
        "WITH nope AS (SELECT * FROM nope) SELECT * FROM nope",
        "WITH a AS (SELECT * FROM b), b AS (SELECT 1 AS x) SELECT * FROM a",
        "SELECT * FROM (WITH a AS (SELECT 1 AS x) SELECT * FROM a), a",
        "WITH a AS (SELECT 1 AS x) SELECT * FROM main.a",
        "WITH RECURSIVE r AS (SELECT * FROM duckdb_settings) SELECT * FROM r",
        "WITH duckdb_settings AS (SELECT * FROM duckdb_settings) SELECT * FROM duckdb_settings",
        "WITH duckdb_\u212aeywords AS (SELECT 1) SELECT * FROM duckdb_keywords",
    ],
)
def test_names_that_are_neither_catalog_tables_nor_visible_ctes_are_unknown(
    sql: str, catalog: Catalog
) -> None:
    assert run(reads_only_catalog_tables, sql, catalog) == {GuardViolation.UNKNOWN_TABLE}


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM 'file.parquet'",
        "SELECT * FROM '/etc/hostname'",
        'SELECT * FROM "/etc/hostname"',
        "SELECT * FROM 's3://bucket/key'",
        "SELECT * FROM 'https://example.com/x.csv'",
        "SELECT * FROM 'data/*.csv'",
        "SELECT * FROM '../secrets.json'",
        "SELECT * FROM 'dump.duckdb'",
        "SELECT * FROM '{\"a\": 1}.json'",
    ],
)
def test_a_string_or_quoted_name_that_is_a_path_is_external_access(
    sql: str, catalog: Catalog
) -> None:
    assert run(reads_only_catalog_tables, sql, catalog) == {GuardViolation.EXTERNAL_ACCESS}


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM gold.dim_drivers",
        "SELECT * FROM information_schema.tables",
        "SELECT * FROM pg_catalog.pg_tables",
        "SELECT * FROM main.main.dim_drivers",
        "SELECT * FROM db.main.dim_drivers",
        "SELECT * FROM memory.main.dim_drivers",
        "SELECT * FROM temp.main.x",
        "SELECT * FROM system.main.duckdb_settings",
        "SELECT * FROM a.b.c.d",
        "SELECT * FROM dim_drivers d JOIN other.mart_race_results r ON true",
        "WITH a AS (SELECT 1) SELECT * FROM gold.a",
    ],
)
def test_a_schema_or_catalog_other_than_main_is_not_gold(sql: str, catalog: Catalog) -> None:
    assert run(qualifies_tables_only_as_main, sql, catalog) == {GuardViolation.NON_GOLD_SCHEMA}


def test_a_badly_qualified_table_is_reported_once_not_also_as_unknown(catalog: Catalog) -> None:
    sql = "SELECT * FROM information_schema.tables"

    assert run(reads_only_catalog_tables, sql, catalog) == set()


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM range(10)",
        "SELECT * FROM range(1, 10, 2)",
        "SELECT * FROM generate_series(1, 3) g(x)",
        "SELECT * FROM unnest([1, 2])",
        "SELECT * FROM dim_drivers, unnest([1, 2])",
        "SELECT * FROM dim_drivers CROSS JOIN unnest([1, 2]) u(n)",
        "SELECT * FROM dim_drivers, LATERAL (SELECT 1)",
        "SELECT * FROM dim_drivers, LATERAL unnest([1])",
        "SELECT * FROM (VALUES (1), (2)) v(a)",
        "SELECT * FROM (SELECT 1) s",
        "SELECT * FROM dim_drivers NATURAL JOIN dim_races",
    ],
)
def test_the_small_allow_list_of_table_functions_and_plain_sources_pass(
    sql: str, catalog: Catalog
) -> None:
    assert run(uses_only_allowed_table_functions, sql, catalog) == set()
    assert run(uses_plain_sources, sql, catalog) == set()


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM read_csv('x')",
        "SELECT * FROM read_parquet('x')",
        "SELECT * FROM main.read_csv('x')",
        "SELECT * FROM query_table('dim_drivers')",
        "SELECT * FROM query('select 1')",
        "SELECT * FROM glob('*')",
        "SELECT * FROM test_all_types()",
        "SELECT * FROM repeat_row(1, 2)",
        "SELECT * FROM json_each('x')",
        "SELECT * FROM duckdb_settings()",
        "SELECT * FROM pragma_version()",
        "SELECT * FROM sniff_csv('x')",
        "SELECT * FROM dim_drivers, LATERAL read_csv('x')",
        "SELECT * FROM dim_drivers JOIN read_csv('x') ON true",
        "SELECT * FROM dim_drivers WHERE id IN (SELECT * FROM read_csv('x'))",
        "SELECT * FROM (SELECT * FROM glob('/etc/*'))",
        "WITH a AS (SELECT * FROM read_csv('x')) SELECT * FROM a",
    ],
)
def test_every_other_table_function_is_rejected(sql: str, catalog: Catalog) -> None:
    assert GuardViolation.FORBIDDEN_FUNCTION in (
        run(uses_only_allowed_table_functions, sql, catalog) | run(uses_plain_sources, sql, catalog)
    )


def test_a_table_function_is_reported_as_a_forbidden_function(catalog: Catalog) -> None:
    sql = "SELECT * FROM read_csv('/etc/passwd')"

    assert run(uses_only_allowed_table_functions, sql, catalog) == {
        GuardViolation.FORBIDDEN_FUNCTION
    }
