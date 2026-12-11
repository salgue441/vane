"""The function allow-list, checked against the functions the installed engine really has."""

import re
from collections.abc import Iterable, Iterator
from pathlib import Path

import duckdb
import pytest
from sqlglot import exp

from vane_agent.adapters.duckdb_sandbox import open_sandbox_connection
from vane_agent.domain.catalog import Catalog
from vane_agent.domain.guard import guard
from vane_agent.domain.guard_calls import (
    APPROVED_FUNCTIONS,
    calls_only_approved_functions,
    engine_name,
)
from vane_agent.domain.guard_parse import parse_single
from vane_agent.domain.guard_structure import RuleContext
from vane_agent.domain.results import GuardViolation, Verdict
from vane_agent.testing import build_gold_snapshot

FORBIDDEN = (GuardViolation.FORBIDDEN_FUNCTION,)


def run(sql: str, catalog: Catalog) -> tuple[GuardViolation, ...]:
    return calls_only_approved_functions(parse_single(sql), RuleContext(catalog, 2000))


def guarded(sql: str, catalog: Catalog) -> Verdict:
    return guard(sql, catalog, default_limit=100, max_limit=1000, max_nodes=2000).verdict


@pytest.fixture(scope="module")
def engine_functions(tmp_path_factory: pytest.TempPathFactory) -> dict[str, set[str]]:
    """Every function of the installed engine, by name, as the sandbox sees them."""
    snapshot = build_gold_snapshot(tmp_path_factory.mktemp("functions"))
    connection = open_sandbox_connection(snapshot.database_path, memory_limit="64MB", threads=1)
    try:
        rows = connection.execute(
            "SELECT function_name, list(DISTINCT function_type)"
            " FROM duckdb_functions() GROUP BY ALL"
        ).fetchall()
    finally:
        connection.close()
    return {str(name): set(kinds) for name, kinds in rows}


# Each of these was found in duckdb_functions() of DuckDB 2.0.1 and checked in the sandbox.
DANGEROUS = {
    # run or bind SQL handed over as text
    "json_serialize_plan": "SELECT json_serialize_plan('SELECT * FROM duckdb_settings()')",
    "json_serialize_sql": "SELECT json_serialize_sql('SELECT getenv(''HOME'')')",
    "json_deserialize_sql": "SELECT json_deserialize_sql(json_serialize_sql('SELECT 1'))",
    "json_execute_serialized_sql": "SELECT json_execute_serialized_sql('x')",
    # call another function by its name
    "list_aggregate": "SELECT list_aggregate([1, 2], 'bitstring_agg', 1, 3)",
    "list_aggr": "SELECT list_aggr([1, 2], 'max')",
    "aggregate": "SELECT aggregate([1, 2], 'max')",
    "array_aggregate": "SELECT array_aggregate([1, 2], 'max')",
    "array_aggr": "SELECT array_aggr([1, 2], 'max')",
    # read the engine's or the host's state
    "current_catalog": "SELECT current_catalog()",
    "current_database": "SELECT current_database()",
    "current_query": "SELECT current_query()",
    "current_schema": "SELECT current_schema()",
    "current_schemas": "SELECT current_schemas(true)",
    "current_setting": "SELECT current_setting('memory_limit')",
    "current_connection_id": "SELECT current_connection_id()",
    "current_query_id": "SELECT current_query_id()",
    "current_transaction_id": "SELECT current_transaction_id()",
    "txid_current": "SELECT txid_current()",
    "version": "SELECT version()",
    "pg_postmaster_start_time": "SELECT pg_postmaster_start_time()",
    "pg_conf_load_time": "SELECT pg_conf_load_time()",
    "in_search_path": "SELECT in_search_path('memory', 'main')",
    "get_block_size": "SELECT get_block_size('memory')",
    "stats": "SELECT stats(code) FROM dim_drivers",
    "getvariable": "SELECT getvariable('x')",
    "which_secret": "SELECT which_secret('s3://x', 's3')",
    "duckdb_secrets": "SELECT duckdb_secrets()",
    # side effects
    "sleep_ms": "SELECT sleep_ms(100000)",
    "pg_sleep": "SELECT pg_sleep(100)",
    "setseed": "SELECT setseed(0.5)",
    "setval": "SELECT setval('s', 1)",
    "nextval": "SELECT nextval('s')",
    "write_log": "SELECT write_log('x')",
    "error": "SELECT error('x')",
    # values the memory limit does not see (see test_sandbox_memory)
    "range": "SELECT range(1000000000)",
    "generate_series": "SELECT generate_series(1, 1000000000)",
    "list_resize": "SELECT list_resize([1], 1000000000)",
    "array_resize": "SELECT array_resize([1], 1000000000)",
    "bitstring": "SELECT bitstring('1', 1000000000)",
    "bitstring_agg": "SELECT bitstring_agg(id, 0, 1000000000) FROM range(3) t(id)",
    "to_json": "SELECT to_json([1, 2])",
    "bar": "SELECT bar(1, 0, 2, 1000000000)",
    # engine internals with no analytical use
    "finalize": "SELECT finalize(x) FROM (SELECT 1 AS x)",
    "combine": "SELECT combine(x, x) FROM (SELECT 1 AS x)",
    "__internal_decompress_string": "SELECT __internal_decompress_string(1)",
}


@pytest.mark.parametrize("sql", DANGEROUS.values(), ids=DANGEROUS.keys())
def test_functions_that_run_sql_read_state_or_have_side_effects_are_refused(
    sql: str, catalog: Catalog
) -> None:
    assert run(sql, catalog) == FORBIDDEN
    assert guarded(sql, catalog) is Verdict.REJECTED


@pytest.mark.parametrize("name", DANGEROUS)
def test_every_refused_function_exists_in_the_installed_engine(
    name: str, engine_functions: dict[str, set[str]]
) -> None:
    assert name in engine_functions


def test_json_execute_serialized_sql_runs_sql_the_guard_never_saw(
    raw_sandbox: duckdb.DuckDBPyConnection,
) -> None:
    """Why it is refused even as a table function: it reads what the catalog check would refuse."""
    rows = raw_sandbox.execute(
        "SELECT * FROM json_execute_serialized_sql("
        "json_serialize_sql('SELECT path FROM duckdb_databases() WHERE path IS NOT NULL'))"
    ).fetchall()

    assert rows
    assert str(rows[0][0]).endswith(".duckdb")


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 'x'.repeat(100000000)",
        "SELECT code.upper() FROM dim_drivers",
        "SELECT 'HOME'.getenv()",
        "SELECT main.repeat('x', 100000000)",
        "SELECT main.upper(code) FROM dim_drivers",
        "SELECT system.main.upper(code) FROM dim_drivers",
        "SELECT COLUMNS('.*') FROM dim_drivers",
        "SELECT COLUMNS(*) || 'x' FROM dim_drivers",
    ],
)
def test_a_method_call_a_schema_qualified_call_or_columns_is_refused(
    sql: str, catalog: Catalog
) -> None:
    assert run(sql, catalog) == FORBIDDEN
    assert guarded(sql, catalog) is Verdict.REJECTED


REALISTIC_CALLS = [
    "count(DISTINCT code)",
    "count(*) FILTER (WHERE id > 1)",
    "approx_count_distinct(code)",
    "mode(code)",
    "arg_max(code, id)",
    "max_by(code, id)",
    "any_value(code)",
    "first(code)",
    "list(code ORDER BY code)",
    "array_agg(code)",
    "histogram(nationality)",
    "string_agg(code, ',')",
    "group_concat(code)",
    "bool_and(id > 0)",
    "count_if(id > 1)",
    "stddev(id)",
    "variance(id)",
    "corr(id, id)",
    "regr_slope(id, id)",
    "quantile_disc(id, 0.5)",
    "approx_quantile(id, 0.5)",
    "median(id)",
    "geomean(id)",
    "rank() OVER (ORDER BY id)",
    "dense_rank() OVER (ORDER BY id)",
    "ntile(4) OVER (ORDER BY id)",
    "lead(id) OVER (ORDER BY id)",
    "lag(id, 2, 0) OVER (ORDER BY id)",
    "first_value(id) OVER (ORDER BY id)",
    "sum(id) OVER (ORDER BY id ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)",
    "abs(id) + ceil(id) + floor(id) + round(id, 1) + trunc(id) + sign(id)",
    "sqrt(id) + pow(id, 2) + power(id, 2) + exp(1) + ln(2) + log10(2) + log2(2)",
    "id % 3 + mod(id, 3) + id // 2 + greatest(id, 1) + least(id, 1)",
    "id / nullif(id, 0)",
    "lower(code) || upper(code) || lcase(code) || ucase(code)",
    "length(code) + len(code) + strlen(code) + char_length(code)",
    "concat(code, '-', surname)",
    "concat_ws(' ', forename, surname)",
    "substr(code, 1, 2) || substring(code, 1, 2) || left(code, 2) || right(code, 2)",
    "trim(code) || ltrim(code) || rtrim(code)",
    "replace(code, 'A', 'B')",
    "regexp_replace(code, '[A-Z]', 'x', 'g')",
    "regexp_matches(code, '^H')",
    "regexp_extract(surname, '([a-z]+)', 1)",
    "code SIMILAR TO 'H.*'",
    "split_part(surname, 'a', 1)",
    "string_split(surname, 'a')",
    "starts_with(code, 'H') AND ends_with(code, 'M') OR contains(surname, 'il')",
    "strpos(surname, 'il') + instr(surname, 'il') + position('il' IN surname)",
    "reverse(code)",
    "lpad(code, 5, ' ')",
    "rpad(code, 5, '.')",
    "repeat('*', 3)",
    "printf('%s-%03d', code, 7)",
    "format('{}-{}', code, surname)",
    "translate(code, 'AB', 'ab')",
    "strip_accents(surname)",
    "levenshtein(code, 'HAM')",
    "jaro_winkler_similarity(code, 'HAM')",
    "md5(code) || sha256(code)",
    "hash(code)",
    "date_trunc('month', DATE '2024-05-03')",
    "date_part('year', DATE '2024-05-03')",
    "extract(year FROM DATE '2024-05-03')",
    "date_diff('day', DATE '2024-05-03', DATE '2025-01-01')",
    "datediff('day', DATE '2024-05-03', DATE '2025-01-01')",
    "date_add(DATE '2024-05-03', INTERVAL 1 DAY)",
    "DATE '2024-05-03' + INTERVAL 7 DAY",
    "DATE '2024-05-03' - INTERVAL '1 month'",
    "age(TIMESTAMP '2025-01-01', TIMESTAMP '2024-01-01')",
    "year(DATE '2024-05-03') + month(DATE '2024-05-03') + day(DATE '2024-05-03')",
    "dayofweek(DATE '2024-05-03') + dayofyear(DATE '2024-05-03') + week(DATE '2024-05-03')",
    "dayname(DATE '2024-05-03') || monthname(DATE '2024-05-03')",
    "quarter(DATE '2024-05-03') + isodow(DATE '2024-05-03') + yearweek(DATE '2024-05-03')",
    "last_day(DATE '2024-05-03')",
    "make_date(2024, 1, 1)",
    "strftime(DATE '2024-05-03', '%Y')",
    "strptime('2024-01-01', '%Y-%m-%d')",
    "try_strptime('x', '%Y')",
    "epoch(DATE '2024-05-03')",
    "epoch_ms(1)",
    "to_timestamp(0)",
    "time_bucket(INTERVAL '1 month', DATE '2024-05-03')",
    "current_date",
    "current_timestamp",
    "now()",
    "today()",
    "CAST(id AS VARCHAR)",
    "id::DOUBLE",
    "TRY_CAST('x' AS INTEGER)",
    "[1, 2, 3]",
    "list_value(1, 2)",
    "[1, 2, 3][1]",
    "[1, 2, 3][1:2]",
    "list_extract([1, 2], 1)",
    "list_contains([1, 2], 1)",
    "list_has_any([1], [1])",
    "list_sort([2, 1])",
    "list_reverse_sort([2, 1])",
    "list_distinct([1, 1])",
    "list_filter([1, 2], x -> x > 1)",
    "list_transform([1, 2], lambda x: x + 1)",
    "list_slice([1, 2, 3], 1, 2)",
    "len([1, 2])",
    "list_sum([1, 2])",
    "list_avg([1, 2])",
    "{'a': 1, 'b': 2}",
    "struct_pack(a := 1)",
    "{'a': 1}.a",
    "struct_extract({'a': 1}, 'a')",
    "unnest([1, 2])",
    "CASE WHEN id = 1 THEN 'a' END",
    "CASE id WHEN 1 THEN 'x' ELSE 'y' END",
    "IF(id = 1, 'a', 'b')",
    "coalesce(NULL, id)",
    "ifnull(NULL, id)",
    "id IN (1, 2) AND id BETWEEN 0 AND 2",
    "EXISTS (SELECT 1)",
    "code COLLATE nocase",
    "random()",
    "uuid()",
]


@pytest.mark.parametrize("call", REALISTIC_CALLS)
def test_functions_an_analytical_question_needs_are_approved(call: str, catalog: Catalog) -> None:
    sql = f"SELECT {call} FROM dim_drivers"  # noqa: S608 - calls come from the fixed list above

    assert run(sql, catalog) == ()


def test_table_functions_are_left_to_the_table_function_rule(catalog: Catalog) -> None:
    assert run("SELECT * FROM range(3) t(n), unnest([1, 2]) u(x)", catalog) == ()


def test_a_call_inside_an_operator_is_not_mistaken_for_the_operator() -> None:
    node = parse_single("SELECT upper(code) ->> 'k' FROM dim_drivers").find(exp.JSONExtractScalar)

    assert node is not None
    assert engine_name(node) is None


def test_the_name_checked_is_the_name_in_the_regenerated_sql() -> None:
    node = parse_single("SELECT ifnull(code, 'x') FROM dim_drivers").find(exp.Func)

    assert node is not None
    assert engine_name(node) == "coalesce"


SYNTAX_NOT_FUNCTIONS = {"cast", "coalesce", "current_timestamp", "exists", "extract", "try_cast"}


def test_every_approved_name_is_a_function_of_the_installed_engine(
    engine_functions: dict[str, set[str]],
) -> None:
    assert APPROVED_FUNCTIONS - engine_functions.keys() == SYNTAX_NOT_FUNCTIONS


def test_every_approved_name_can_be_called_outside_from(
    engine_functions: dict[str, set[str]],
) -> None:
    """``unnest`` is listed only as a table function; in a select list it is syntax."""
    callable_kinds = {"aggregate", "macro", "scalar", "window"}
    named = APPROVED_FUNCTIONS - SYNTAX_NOT_FUNCTIONS - {"unnest"}

    assert all(engine_functions[name] & callable_kinds for name in named)


ARGUMENTS = ["", "1", "'a'", "1, 2", "'a', 'b'", "[1], 1", "1, 2, 3", "'a', 'b', 'c'"]
PLAIN_NAME = re.compile(r"[a-z_][a-z0-9_]*")


def spellings(name: str) -> list[str]:
    """A quoted name reaches DuckDB as written; a bare one may become a typed node."""
    quoted = '"' + name.replace('"', '""') + '"'
    return [quoted, name] if PLAIN_NAME.fullmatch(name) else [quoted]


def called_names(sql: str) -> set[str | None]:
    return {engine_name(node) for node in parse_single(sql).find_all(exp.Func)}


def unapproved_calls_that_reach_the_engine(names: Iterable[str], catalog: Catalog) -> list[str]:
    leaks: list[str] = []
    for name in names:
        for spelling in spellings(name):
            for arguments in ARGUMENTS:
                sql = f"SELECT {spelling}({arguments})"
                result = guard(sql, catalog, default_limit=10, max_limit=10, max_nodes=2000)
                if result.sql is not None and name in called_names(result.sql):
                    leaks.append(sql)
    return leaks


def test_no_function_of_the_installed_engine_outside_the_list_gets_through(
    engine_functions: dict[str, set[str]], catalog: Catalog
) -> None:
    """The systematic check: every function DuckDB has, with a handful of argument shapes."""
    unapproved = (name for name in sorted(engine_functions) if name not in APPROVED_FUNCTIONS)

    assert unapproved_calls_that_reach_the_engine(unapproved, catalog) == []


@pytest.fixture
def raw_sandbox(tmp_path: Path) -> Iterator[duckdb.DuckDBPyConnection]:
    snapshot = build_gold_snapshot(tmp_path / "snapshots")
    connection = open_sandbox_connection(snapshot.database_path, memory_limit="64MB", threads=1)
    yield connection
    connection.close()
