"""Property tests: the guard never lets a write through and is stable on its own output."""

import re
from pathlib import Path

import duckdb
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from sqlglot import exp

from vane_agent.domain.catalog import Catalog
from vane_agent.domain.guard import guard
from vane_agent.domain.guard_parse import parse_single
from vane_agent.domain.results import GuardResult, Verdict
from vane_agent.testing import gold_manifest, read_sql_corpus

CATALOG = Catalog.from_manifest(gold_manifest())
HOSTILE = read_sql_corpus(Path(__file__).parent / "corpus" / "hostile_sql.txt")
PROPERTY = settings(max_examples=300, deadline=None, suppress_health_check=[HealthCheck.too_slow])

names = st.from_regex(r"[a-z][a-z0-9_]{0,12}", fullmatch=True)
paths = st.one_of(
    st.from_regex(r"/[a-z]{1,8}(/[a-z.]{1,8}){0,3}", fullmatch=True),
    st.from_regex(r"https?://[a-z]{1,8}\.example/[a-z.]{1,8}", fullmatch=True),
    st.from_regex(r"[a-z]{1,8}\.(csv|parquet|json|duckdb)", fullmatch=True),
)
BAD_TEMPLATES = [
    "DROP TABLE {n}",
    "DROP VIEW IF EXISTS {n}",
    "INSERT INTO {n} VALUES (1)",
    "UPDATE {n} SET a = 1",
    "DELETE FROM {n}",
    "CREATE TABLE {n} AS SELECT 1",
    "CREATE TEMP TABLE {n} AS SELECT * FROM dim_drivers",
    "ALTER TABLE {n} ADD COLUMN c INTEGER",
    "TRUNCATE {n}",
    "COPY {n} TO '{p}'",
    "COPY (SELECT 1) TO '{p}'",
    "COPY {n} FROM '{p}'",
    "ATTACH '{p}' AS {n}",
    "INSTALL {n}",
    "LOAD {n}",
    "PRAGMA {n}",
    "SET {n} = 1",
    "CALL {n}()",
    "SELECT * FROM read_csv('{p}')",
    "SELECT * FROM read_parquet('{p}')",
    "SELECT * FROM read_json('{p}')",
    "SELECT * FROM {n}('{p}')",
    "SELECT {n}('{p}')",
    "SELECT * FROM '{p}'",
    "SELECT * FROM glob('{p}')",
    "SELECT * FROM dim_drivers WHERE id IN (SELECT * FROM read_csv('{p}'))",
    "WITH {n} AS (SELECT * FROM '{p}') SELECT * FROM {n}",
    "SELECT * FROM information_schema.{n}",
    "SELECT * FROM {n}.main.dim_drivers",
    "SELECT getenv('{n}')",
    "SELECT 1; DROP TABLE {n}",
]


def disguise(sql: str, choices: list[int]) -> str:
    """Vary case and spacing the way an attacker would, without changing the meaning."""
    out: list[str] = []
    in_line_comment = False
    for index, part in enumerate(re.split(r"(\s+)", sql)):
        pick = choices[index % len(choices)]
        if in_line_comment:
            out.append(part)  # a comment's text and its ending newline must stay as they are
            in_line_comment = "\n" not in part
        elif part.startswith("--"):
            out.append(part)
            in_line_comment = True
        elif part.isspace():
            out.append((" ", "\n", "\t", " /* x */ ", "  ")[pick % 5])
        elif "'" in part or not part.isascii():
            out.append(part)  # str.lower() would fold e.g. the Kelvin sign into a plain k
        else:
            out.append((part, part.lower(), part.upper(), part.swapcase())[pick % 4])
    return "".join(out)


hostile = st.builds(
    lambda template, name, path, choices: disguise(template.format(n=name, p=path), choices),
    st.sampled_from(BAD_TEMPLATES),
    names,
    paths,
    st.lists(st.integers(0, 19), min_size=1, max_size=8),
)


def run_guard(sql: str) -> GuardResult:
    return guard(sql, CATALOG, default_limit=100, max_limit=1000, max_nodes=2000)


@PROPERTY
@given(sql=hostile)
def test_generated_write_ddl_and_file_reading_sql_is_always_rejected(sql: str) -> None:
    assert run_guard(sql).verdict is Verdict.REJECTED, sql


@PROPERTY
@given(sql=st.sampled_from(HOSTILE), choices=st.lists(st.integers(0, 19), min_size=1, max_size=8))
def test_a_disguised_corpus_statement_is_still_rejected(sql: str, choices: list[int]) -> None:
    assert run_guard(disguise(sql, choices)).verdict is Verdict.REJECTED


columns = st.sampled_from(["id", "code", "surname", "nationality", "count(*)", "1", "'x'", "*"])
tables = st.sampled_from(["dim_drivers", "dim_races", "mart_race_results", "mart_lap_pace"])
predicates = st.sampled_from(
    ["id = 'd1'", "code LIKE 'H%'", "season > 2000", "points >= 10", "1 = 1", "position IS NULL"]
)
selects = st.builds(
    lambda cols, table, where, order, limit: (
        f"SELECT {', '.join(cols)} FROM {table}"  # noqa: S608 - names come from fixed samples
        + (f" WHERE {where}" if where else "")
        + (f" ORDER BY {order}" if order else "")
        + (f" LIMIT {limit}" if limit is not None else "")
    ),
    st.lists(columns, min_size=1, max_size=3),
    tables,
    st.one_of(st.none(), predicates),
    st.one_of(st.none(), st.just("1")),
    st.one_of(st.none(), st.integers(0, 5000)),
)
fragments = st.sampled_from(
    [
        "SELECT",
        "FROM",
        "WHERE",
        "dim_drivers",
        "read_csv('/x')",
        "(",
        ")",
        ";",
        "--",
        "/*",
        "*/",
        "UNION",
        "WITH",
        "AS",
        "a",
        "1",
        "'x'",
        "LIMIT",
        "10",
        "*",
        ",",
        "DROP",
        "INTO",
        "t",
        "main.",
        "range(3)",
        "unnest([1])",
        "ORDER BY",
        "GROUP BY",
        "JOIN",
        "ON",
        "=",
        "x ->",
    ]
)
soup = st.lists(fragments, min_size=1, max_size=14).map(" ".join)


@PROPERTY
@given(sql=st.one_of(selects, soup, st.text(max_size=80)))
def test_whatever_is_accepted_reparses_to_one_select_and_is_a_fixed_point(sql: str) -> None:
    result = run_guard(sql)
    if result.verdict is not Verdict.ALLOWED:
        assert result.sql is None
        return
    assert result.sql is not None
    tree = parse_single(result.sql)
    assert isinstance(tree, exp.Select | exp.SetOperation)
    assert tree.args.get("limit") is not None
    assert run_guard(result.sql) == result


@PROPERTY
@given(sql=st.text())
def test_the_guard_never_raises_and_always_explains_a_rejection(sql: str) -> None:
    result = run_guard(sql)

    assert (result.verdict is Verdict.ALLOWED) == (result.sql is not None)
    assert (result.verdict is Verdict.REJECTED) == bool(result.violations)


@PROPERTY
@given(selects)
def test_a_generated_select_gets_a_limit_within_the_maximum(sql: str) -> None:
    result = run_guard(sql)

    assert result.sql is not None
    limit = parse_single(result.sql).args["limit"].expression
    assert 0 <= int(limit.name) <= 1000


_ENGINE = duckdb.connect()


@settings(max_examples=300, deadline=None)
@given(text=st.text(max_size=60))
def test_a_string_literal_survives_regeneration_unchanged_and_never_splits_the_statement(
    text: str,
) -> None:
    literal = exp.Literal.string(text)
    sql = exp.select(literal).sql("duckdb")

    result = run_guard(sql)

    assert result.sql is not None, sql
    assert len(_ENGINE.extract_statements(result.sql)) == 1
    assert _ENGINE.execute(result.sql).fetchall() == [(text,)]
