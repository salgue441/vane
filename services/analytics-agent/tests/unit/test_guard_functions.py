from collections.abc import Callable, Iterable

import duckdb
import pytest
from sqlglot import exp

from vane_agent.domain.catalog import Catalog
from vane_agent.domain.guard_functions import (
    calls_no_forbidden_function,
    function_name,
    passes_no_path_to_unknown_functions,
)
from vane_agent.domain.guard_parse import parse_single
from vane_agent.domain.guard_structure import RuleContext
from vane_agent.domain.results import GuardViolation

Rule = Callable[[exp.Expr, RuleContext], Iterable[GuardViolation]]
FORBIDDEN = {GuardViolation.FORBIDDEN_FUNCTION}
EXTERNAL = {GuardViolation.EXTERNAL_ACCESS}


def run(rule: Rule, sql: str, catalog: Catalog) -> set[GuardViolation]:
    return set(rule(parse_single(sql), RuleContext(catalog, 1000)))


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM read_csv('x')",
        "SELECT * FROM read_parquet('x')",
        "SELECT * FROM READ_CSV('x')",
        "SELECT * FROM Read_Json('x')",
        "SELECT * FROM read_text('x')",
        "SELECT * FROM read_blob('x')",
        "SELECT * FROM main.read_csv('x')",
        "SELECT read_csv_auto('x')",
        "SELECT * FROM glob('*')",
        "SELECT * FROM parquet_scan('x')",
        "SELECT * FROM parquet_metadata('x')",
        "SELECT * FROM sniff_csv('x')",
        "SELECT * FROM sqlite_scan('x', 'y')",
        "SELECT * FROM iceberg_scan('x')",
        "SELECT * FROM st_read('x')",
        "SELECT * FROM scan_anything('x')",
        "SELECT * FROM some_table_scan('x')",
        "SELECT load_extension('x')",
    ],
)
def test_functions_that_read_files_or_the_network_are_external_access(
    sql: str, catalog: Catalog
) -> None:
    assert GuardViolation.EXTERNAL_ACCESS in run(calls_no_forbidden_function, sql, catalog)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT getenv('HOME')",
        "SELECT GETENV('HOME')",
        "SELECT current_setting('threads')",
        "SELECT getvariable('x')",
        "SELECT * FROM query('select 1')",
        "SELECT * FROM query_table('dim_drivers')",
        "SELECT * FROM duckdb_settings()",
        "SELECT * FROM duckdb_secrets()",
        "SELECT * FROM duckdb_databases()",
        "SELECT * FROM pragma_database_list()",
        "SELECT nextval('s')",
        "SELECT currval('s')",
        "SELECT write_log('x')",
        "SELECT bar(1, 0, 2, 10)",
    ],
)
def test_functions_that_reach_host_state_or_run_nested_sql_are_forbidden(
    sql: str, catalog: Catalog
) -> None:
    assert run(calls_no_forbidden_function, sql, catalog) == FORBIDDEN


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT count(*), sum(points), avg(points) FROM mart_race_results",
        "SELECT upper(code), lower(code), length(code) FROM dim_drivers",
        "SELECT strftime(race_date, '%Y/%m'), date_trunc('month', race_date) FROM dim_races",
        "SELECT list_transform([1, 2], x -> x + 1)",
        "SELECT regexp_matches(name, '/etc/passwd') FROM dim_races",
        "SELECT median(points), mode(points), quantile_cont(points, 0.5) FROM mart_race_results",
        "SELECT string_agg(code, ',') FROM dim_drivers",
        "SELECT row_number() OVER (PARTITION BY race_id ORDER BY position) FROM mart_race_results",
        "SELECT unnest([1, 2, 3])",
        "SELECT * FROM range(10)",
        "SELECT coalesce(position, 0), try_cast(grid AS INTEGER) FROM mart_race_results",
        "SELECT epoch_ms(1), current_date, now(), random(), uuid()",
    ],
)
def test_ordinary_scalar_aggregate_and_window_functions_pass(sql: str, catalog: Catalog) -> None:
    assert run(calls_no_forbidden_function, sql, catalog) == set()


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT foo('/etc/passwd')",
        "SELECT foo('~/x')",
        "SELECT foo('../x')",
        "SELECT foo('https://example.com/x')",
        "SELECT foo('s3://bucket/key')",
        "SELECT foo('file:///etc/passwd')",
        "SELECT foo('data.parquet')",
        "SELECT foo('C:\\\\x')",
        "SELECT foo(path := '/etc/x')",
        "SELECT foo('a', bar('/x'))",
        "SELECT foo(1, 'x', 2, '/etc/hostname')",
        "SELECT * FROM dim_drivers WHERE id = foo('/etc/hostname')",
        "SELECT main.foo('/etc/hostname')",
    ],
)
def test_an_unknown_function_given_a_path_or_url_is_external_access(
    sql: str, catalog: Catalog
) -> None:
    assert run(passes_no_path_to_unknown_functions, sql, catalog) == EXTERNAL


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT foo('hello')",
        "SELECT foo(1, 2)",
        "SELECT * FROM dim_drivers WHERE nationality = '/etc/passwd'",
        "SELECT strftime(race_date, '%Y/%m') FROM dim_races",
        "SELECT regexp_matches(name, '/etc/passwd') FROM dim_races",
        "SELECT '/etc/passwd'",
        "SELECT upper('/etc/passwd')",
    ],
)
def test_paths_in_data_or_known_functions_are_just_text(sql: str, catalog: Catalog) -> None:
    assert run(passes_no_path_to_unknown_functions, sql, catalog) == set()


KELVIN_KURTOSIS = "\N{KELVIN SIGN}urtosis"


def test_a_function_name_is_folded_like_duckdb_folds_it() -> None:
    calls = parse_single(f'SELECT "{KELVIN_KURTOSIS}"(1), KURTOSIS(1)').find_all(exp.Func)

    assert [function_name(call) for call in calls] == [KELVIN_KURTOSIS, "kurtosis"]


def test_the_engine_does_not_resolve_a_non_ascii_name_to_a_builtin() -> None:
    """Why str.lower is wrong for names: it maps the Kelvin sign onto k, DuckDB does not."""
    with pytest.raises(duckdb.CatalogException):
        duckdb.connect().execute(f'SELECT "{KELVIN_KURTOSIS}"(1)')
