import pytest
from sqlglot import exp

from vane_agent.domain.guard_parse import MAX_SQL_CHARS, GuardRejectedError, parse_single
from vane_agent.domain.results import GuardViolation


def rejection_of(sql: str) -> tuple[GuardViolation, ...]:
    with pytest.raises(GuardRejectedError) as caught:
        parse_single(sql)
    return caught.value.violations


def test_one_select_is_returned_as_its_syntax_tree() -> None:
    assert isinstance(parse_single("SELECT 1"), exp.Select)


@pytest.mark.parametrize(
    "sql",
    ["SELECT 1;", "SELECT 1; ", "SELECT 1 -- trailing", "/* lead */ SELECT 1", "SELECT 1;;"],
)
def test_a_trailing_terminator_or_comment_is_not_a_second_statement(sql: str) -> None:
    assert isinstance(parse_single(sql), exp.Select)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 1; SELECT 2",
        "SELECT 1; DROP TABLE dim_drivers",
        "SELECT 1;; SELECT 2",
        ";SELECT 1; SELECT 2",
        "SELECT 1\x00; DROP TABLE t",
        "SELECT 'a\\'; DROP TABLE t; --'",
    ],
)
def test_stacked_statements_are_rejected(sql: str) -> None:
    assert rejection_of(sql) == (GuardViolation.MULTIPLE_STATEMENTS,)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 'a;b'",
        "SELECT 1 /* ; DROP TABLE t */",
        "SELECT 1 -- ; DROP TABLE t",
        "SELECT $$a; DROP TABLE t$$",
        "SELECT $tag$ ; DROP $tag$",
        "SELECT E'a\\'; DROP TABLE t; --'",
        'SELECT 1 AS "a;b"',
    ],
)
def test_a_semicolon_inside_a_string_comment_or_identifier_is_not_a_separator(sql: str) -> None:
    assert isinstance(parse_single(sql), exp.Select)


@pytest.mark.parametrize("sql", ["", "   ", "\n", "-- only a comment", "/* c */", ";", " ; ;"])
def test_nothing_to_run_is_not_parseable(sql: str) -> None:
    assert rejection_of(sql) == (GuardViolation.NOT_PARSEABLE,)


@pytest.mark.parametrize(
    "sql",
    ["SELECT 'abc", 'SELECT "abc', "SELECT 1 /* open", "SELECT 1 WHERE", "SELEC 1", "("],
)
def test_text_that_is_not_sql_is_not_parseable(sql: str) -> None:
    assert rejection_of(sql) == (GuardViolation.NOT_PARSEABLE,)


def test_statements_sqlglot_cannot_model_come_back_as_commands_for_the_rules_to_judge() -> None:
    assert isinstance(parse_single("EXPLAIN ANALYZE SELECT 1"), exp.Command)


def test_deeply_nested_input_is_rejected_not_crashed() -> None:
    sql = "SELECT " + "(" * 5000 + "1" + ")" * 5000

    assert rejection_of(sql) in {
        (GuardViolation.NOT_PARSEABLE,),
        (GuardViolation.TOO_COMPLEX,),
    }


def test_input_longer_than_the_limit_is_too_complex_before_it_is_parsed() -> None:
    sql = "SELECT 1" + " " * MAX_SQL_CHARS

    assert rejection_of(sql) == (GuardViolation.TOO_COMPLEX,)
