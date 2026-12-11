import dataclasses

import pytest

from vane_agent.domain.errors import ExecutionError, ExecutionErrorKind
from vane_agent.domain.results import GuardResult, GuardViolation, QueryResult, Verdict


def test_an_allowed_result_carries_sql_and_no_violations() -> None:
    result = GuardResult(Verdict.ALLOWED, "SELECT 1 LIMIT 10", ())

    assert result.allowed
    assert result.sql == "SELECT 1 LIMIT 10"


def test_a_rejected_result_has_no_sql() -> None:
    result = GuardResult(Verdict.REJECTED, None, (GuardViolation.NOT_A_SELECT,))

    assert not result.allowed
    assert result.sql is None


def test_the_violations_are_the_documented_ones() -> None:
    assert {violation.name for violation in GuardViolation} == {
        "NOT_PARSEABLE",
        "MULTIPLE_STATEMENTS",
        "NOT_A_SELECT",
        "WRITE_OR_DDL",
        "FORBIDDEN_FUNCTION",
        "UNKNOWN_TABLE",
        "NON_GOLD_SCHEMA",
        "EXTERNAL_ACCESS",
        "TOO_COMPLEX",
        "INVALID_LIMIT",
    }


def test_results_are_immutable() -> None:
    result = QueryResult(("a",), ("INTEGER",), ((1,),), truncated=False, elapsed_ms=1.5)

    with pytest.raises(dataclasses.FrozenInstanceError):
        result.truncated = True  # type: ignore[misc]  # proving immutability is the point


def test_an_execution_error_names_its_kind_and_message() -> None:
    error = ExecutionError(ExecutionErrorKind.TIMEOUT, "took too long")

    assert error.kind is ExecutionErrorKind.TIMEOUT
    assert error.message == "took too long"
    assert str(error) == "took too long"


def test_the_execution_error_kinds_are_the_documented_ones() -> None:
    assert {kind.name for kind in ExecutionErrorKind} == {
        "BINDER",
        "SYNTAX",
        "TIMEOUT",
        "MEMORY",
        "OTHER",
    }
