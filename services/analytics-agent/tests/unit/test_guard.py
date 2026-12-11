from pathlib import Path

import duckdb
import pytest
from sqlglot import exp

from vane_agent.domain import guard as guard_module
from vane_agent.domain.catalog import Catalog
from vane_agent.domain.guard import guard
from vane_agent.domain.results import GuardResult, GuardViolation, Verdict
from vane_agent.testing import build_gold_snapshot, read_sql_corpus


def check(sql: str, catalog: Catalog, *, max_nodes: int = 2000) -> GuardResult:
    return guard(sql, catalog, default_limit=100, max_limit=1000, max_nodes=max_nodes)


def test_a_plain_select_is_allowed_with_a_limit_added(catalog: Catalog) -> None:
    result = check("select code from dim_drivers where nationality = 'British'", catalog)

    assert result == GuardResult(
        Verdict.ALLOWED,
        "SELECT code FROM dim_drivers WHERE nationality = 'British' LIMIT 100",
        (),
    )
    assert result.allowed


def test_comments_are_stripped_from_the_sql_to_run(catalog: Catalog) -> None:
    sql = "/* header; DROP TABLE x */ SELECT 1 -- trailing; DROP TABLE y"

    assert check(sql, catalog).sql == "SELECT 1 LIMIT 100"


def test_a_cte_query_is_allowed(catalog: Catalog) -> None:
    sql = (
        "WITH wins AS (SELECT driver_id, count(*) AS n FROM mart_race_results"
        " WHERE position = 1 GROUP BY driver_id)"
        " SELECT d.code, w.n FROM wins w JOIN dim_drivers d ON d.id = w.driver_id ORDER BY w.n DESC"
    )

    result = check(sql, catalog)

    assert result.allowed
    assert result.sql is not None
    assert result.sql.endswith("ORDER BY w.n DESC LIMIT 100")


@pytest.mark.parametrize(
    ("sql", "expected"),
    [
        ("SELECT 1; SELECT 2", GuardViolation.MULTIPLE_STATEMENTS),
        ("SELECT 'x", GuardViolation.NOT_PARSEABLE),
        ("", GuardViolation.NOT_PARSEABLE),
        ("DROP TABLE dim_drivers", GuardViolation.WRITE_OR_DDL),
        ("DELETE FROM dim_drivers", GuardViolation.WRITE_OR_DDL),
        ("COPY (SELECT 1) TO 'x.csv'", GuardViolation.WRITE_OR_DDL),
        ("ATTACH 'x.db'", GuardViolation.WRITE_OR_DDL),
        ("INSTALL httpfs", GuardViolation.WRITE_OR_DDL),
        ("EXPLAIN ANALYZE SELECT 1", GuardViolation.NOT_A_SELECT),
        ("PIVOT dim_drivers ON code USING count(*)", GuardViolation.NOT_A_SELECT),
        ("SELECT * FROM read_csv('/etc/passwd')", GuardViolation.EXTERNAL_ACCESS),
        ("SELECT * FROM read_csv('/etc/passwd')", GuardViolation.FORBIDDEN_FUNCTION),
        ("SELECT getenv('HOME')", GuardViolation.FORBIDDEN_FUNCTION),
        ("SELECT * FROM nope", GuardViolation.UNKNOWN_TABLE),
        ("SELECT * FROM information_schema.tables", GuardViolation.NON_GOLD_SCHEMA),
        ("SELECT * FROM '/etc/hostname'", GuardViolation.EXTERNAL_ACCESS),
        ("SELECT 1 LIMIT (SELECT 1)", GuardViolation.INVALID_LIMIT),
        ("SELECT repeat('x', 100000000)", GuardViolation.FORBIDDEN_FUNCTION),
    ],
)
def test_a_rejected_statement_names_what_it_broke(
    sql: str, expected: GuardViolation, catalog: Catalog
) -> None:
    result = check(sql, catalog)

    assert result.verdict is Verdict.REJECTED
    assert result.sql is None
    assert expected in result.violations
    assert not result.allowed


def test_violations_are_unique_and_in_declaration_order(catalog: Catalog) -> None:
    sql = "SELECT * FROM read_csv('/etc/passwd'), read_csv('/etc/hostname'), nope"

    violations = check(sql, catalog).violations

    assert len(violations) == len(set(violations))
    assert list(violations) == sorted(violations, key=list(GuardViolation).index)


def test_a_statement_over_the_node_budget_is_only_reported_as_too_complex(
    catalog: Catalog,
) -> None:
    sql = "SELECT * FROM nope WHERE x = 1" + " AND x = 1" * 50

    assert check(sql, catalog, max_nodes=30).violations == (GuardViolation.TOO_COMPLEX,)


def test_a_statement_that_overflows_the_stack_is_rejected_not_raised(
    catalog: Catalog, monkeypatch: pytest.MonkeyPatch
) -> None:
    def explode(_sql: str) -> exp.Expr:
        raise RecursionError

    monkeypatch.setattr(guard_module, "parse_single", explode)

    assert check("SELECT 1", catalog).violations == (GuardViolation.TOO_COMPLEX,)


@pytest.mark.parametrize(("default_limit", "max_limit"), [(0, 10), (-1, 10), (10, 0), (100, 10)])
def test_nonsensical_limits_are_a_programming_error(
    default_limit: int, max_limit: int, catalog: Catalog
) -> None:
    with pytest.raises(ValueError, match="limit"):
        guard("SELECT 1", catalog, default_limit=default_limit, max_limit=max_limit, max_nodes=10)


def test_what_is_regenerated_is_checked_again(
    catalog: Catalog, monkeypatch: pytest.MonkeyPatch
) -> None:
    def sneak(tree: exp.Expr, *, default_limit: int, max_limit: int) -> exp.Expr:  # noqa: ARG001
        return exp.maybe_parse("SELECT * FROM nope", dialect="duckdb")

    monkeypatch.setattr(guard_module, "apply_limit", sneak)

    result = check("SELECT 1", catalog)

    assert result.violations == (GuardViolation.UNKNOWN_TABLE,)
    assert result.sql is None


def test_the_output_is_a_fixed_point_of_the_guard(catalog: Catalog) -> None:
    first = check("select * from dim_drivers d -- c\n where d.id = 'd1' order by 1", catalog)
    assert first.sql is not None

    second = check(first.sql, catalog)

    assert second == first


REALISTIC = read_sql_corpus(Path(__file__).parent / "corpus" / "realistic_sql.txt")


@pytest.mark.parametrize("sql", REALISTIC)
def test_normalised_sql_gives_the_same_rows_as_the_original(
    sql: str, catalog: Catalog, tmp_path: Path
) -> None:
    ref = build_gold_snapshot(tmp_path)
    result = guard(sql, catalog, default_limit=1000, max_limit=1000, max_nodes=2000)
    assert result.sql is not None, result.violations

    with duckdb.connect(str(ref.database_path), read_only=True) as connection:
        expected = connection.execute(sql).fetchall()
        actual = connection.execute(result.sql).fetchall()

    assert actual == expected[:1000]


def test_the_deprecated_arrow_lambda_is_normalised_to_the_syntax_duckdb_2_accepts(
    catalog: Catalog,
) -> None:
    result = check("SELECT list_transform([1, 2, 3], x -> x * 2)", catalog)

    assert result.sql is not None
    relation = duckdb.sql(result.sql)
    assert relation is not None
    assert relation.fetchall() == [([2, 4, 6],)]
