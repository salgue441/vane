"""First guard stage: turn text into exactly one syntax tree, or say why not."""

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

from vane_agent.domain.results import GuardViolation

MAX_SQL_CHARS = 100_000
"""Longest statement the guard will even tokenise."""

DIALECT = "duckdb"


class GuardRejectedError(Exception):
    """The text cannot be reduced to one statement.

    Attributes:
        violations: Why, in a stable order.

    """

    def __init__(self, *violations: GuardViolation) -> None:
        """Create the rejection.

        Args:
            *violations: The rules the text broke.

        """
        super().__init__(", ".join(violation.value for violation in violations))
        self.violations = violations


def parse_single(sql: str) -> exp.Expr:
    """Parse ``sql`` in the DuckDB dialect into one statement.

    Empty statements (a trailing ``;``, comments) are not statements. A
    statement sqlglot does not understand comes back as an
    :class:`~sqlglot.expressions.Command`; judging it is the rules' job.

    Args:
        sql: Untrusted text.

    Returns:
        The one statement's syntax tree.

    Raises:
        GuardRejectedError: The text is too long, cannot be parsed, holds no statement
            or holds several.

    """
    if len(sql) > MAX_SQL_CHARS:
        raise GuardRejectedError(GuardViolation.TOO_COMPLEX)
    statements = [tree for tree in _parse(sql) if tree is not None]
    if not statements:
        raise GuardRejectedError(GuardViolation.NOT_PARSEABLE)
    if len(statements) > 1:
        raise GuardRejectedError(GuardViolation.MULTIPLE_STATEMENTS)
    return statements[0]


def _parse(sql: str) -> list[exp.Expr | None]:
    try:
        return sqlglot.parse(sql, read=DIALECT)
    except SqlglotError as error:
        raise GuardRejectedError(GuardViolation.NOT_PARSEABLE) from error
    except RecursionError as error:
        raise GuardRejectedError(GuardViolation.TOO_COMPLEX) from error
