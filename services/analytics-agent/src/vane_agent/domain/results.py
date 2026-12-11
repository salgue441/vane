"""Value types the guard and the query engine return."""

from dataclasses import dataclass
from enum import StrEnum


class Verdict(StrEnum):
    """Whether the guard lets a statement through."""

    ALLOWED = "allowed"
    REJECTED = "rejected"


class GuardViolation(StrEnum):
    """Why the guard rejected a statement."""

    NOT_PARSEABLE = "not_parseable"
    MULTIPLE_STATEMENTS = "multiple_statements"
    NOT_A_SELECT = "not_a_select"
    WRITE_OR_DDL = "write_or_ddl"
    FORBIDDEN_FUNCTION = "forbidden_function"
    UNKNOWN_TABLE = "unknown_table"
    NON_GOLD_SCHEMA = "non_gold_schema"
    EXTERNAL_ACCESS = "external_access"
    TOO_COMPLEX = "too_complex"
    INVALID_LIMIT = "invalid_limit"


@dataclass(frozen=True, slots=True)
class GuardResult:
    """The guard's decision about one statement.

    Attributes:
        verdict: Whether the statement may run.
        sql: The statement regenerated from its syntax tree, comments
            stripped and a row limit applied; ``None`` when rejected. This
            text, not the input, is what must be executed.
        violations: Every rule the statement broke, in a stable order.

    """

    verdict: Verdict
    sql: str | None
    violations: tuple[GuardViolation, ...]

    @property
    def allowed(self) -> bool:
        """Whether ``sql`` may be executed."""
        return self.verdict is Verdict.ALLOWED


@dataclass(frozen=True, slots=True)
class QueryResult:
    """Rows a query returned.

    Attributes:
        columns: Column names in order.
        types: DuckDB type names, aligned with ``columns``.
        rows: At most the requested number of rows.
        truncated: Whether the query had more rows than were returned.
        elapsed_ms: Wall-clock time the engine took, in milliseconds.

    """

    columns: tuple[str, ...]
    types: tuple[str, ...]
    rows: tuple[tuple[object, ...], ...]
    truncated: bool
    elapsed_ms: float
