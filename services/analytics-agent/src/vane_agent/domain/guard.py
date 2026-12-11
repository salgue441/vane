"""The guard: untrusted SQL in, either a normalised read-only SELECT or reasons out.

The guard is default-deny. It parses with sqlglot's DuckDB dialect, applies
small independent rules over the syntax tree, and returns SQL regenerated from
that tree, so what runs is what was inspected: comments, stacked statements and
odd spellings never reach the engine. The regenerated text is parsed and
checked once more. The guard is the first line of defence; the sandbox is the
enforcement.
"""

from collections.abc import Callable, Iterable

from sqlglot import exp

from vane_agent.domain.catalog import Catalog
from vane_agent.domain.guard_calls import calls_only_approved_functions
from vane_agent.domain.guard_functions import (
    calls_no_forbidden_function,
    passes_no_path_to_unknown_functions,
)
from vane_agent.domain.guard_growth import bounds_value_growth
from vane_agent.domain.guard_limit import apply_limit, limits_are_plain_integers
from vane_agent.domain.guard_parse import DIALECT, GuardRejectedError, parse_single
from vane_agent.domain.guard_structure import (
    RuleContext,
    fits_complexity_budget,
    has_no_write_nodes,
    is_a_query,
    nests_only_queries,
    selects_something,
    uses_only_plain_clauses,
)
from vane_agent.domain.guard_tables import (
    qualifies_tables_only_as_main,
    reads_only_catalog_tables,
    uses_only_allowed_table_functions,
    uses_plain_sources,
)
from vane_agent.domain.results import GuardResult, GuardViolation, Verdict

type Rule = Callable[[exp.Expr, RuleContext], Iterable[GuardViolation]]

RULES: tuple[Rule, ...] = (
    is_a_query,
    has_no_write_nodes,
    nests_only_queries,
    uses_only_plain_clauses,
    selects_something,
    calls_no_forbidden_function,
    calls_only_approved_functions,
    passes_no_path_to_unknown_functions,
    bounds_value_growth,
    uses_only_allowed_table_functions,
    uses_plain_sources,
    qualifies_tables_only_as_main,
    reads_only_catalog_tables,
    limits_are_plain_integers,
)
"""Every rule a statement must satisfy, after the complexity budget."""

_ORDER = list(GuardViolation)


def guard(
    sql: str,
    catalog: Catalog,
    *,
    default_limit: int,
    max_limit: int,
    max_nodes: int,
) -> GuardResult:
    """Decide whether ``sql`` may run, and normalise it.

    Args:
        sql: Untrusted text, normally written by a language model.
        catalog: The tables a query may read.
        default_limit: ``LIMIT`` added to the outermost query when it has none.
        max_limit: Largest ``LIMIT`` allowed; larger ones are lowered to it.
        max_nodes: Largest syntax tree accepted.

    Returns:
        ``ALLOWED`` with the regenerated SQL (comments stripped, ``LIMIT``
        applied), or ``REJECTED`` with every violation found.

    Raises:
        ValueError: The limits are not ``0 < default_limit <= max_limit``.

    """
    if not 0 < default_limit <= max_limit:
        raise ValueError("limits must satisfy 0 < default_limit <= max_limit")
    context = RuleContext(catalog, max_nodes)
    try:
        return _decide(sql, context, default_limit, max_limit)
    except RecursionError:
        return _rejected((GuardViolation.TOO_COMPLEX,))


def _decide(sql: str, context: RuleContext, default_limit: int, max_limit: int) -> GuardResult:
    problems, tree = _inspect(sql, context)
    if tree is None or problems:
        return _rejected(problems)
    text = apply_limit(tree, default_limit=default_limit, max_limit=max_limit).sql(
        DIALECT, comments=False
    )
    problems, _ = _inspect(text, context)
    return _rejected(problems) if problems else GuardResult(Verdict.ALLOWED, text, ())


def _inspect(sql: str, context: RuleContext) -> tuple[tuple[GuardViolation, ...], exp.Expr | None]:
    try:
        tree = parse_single(sql)
    except GuardRejectedError as error:
        return error.violations, None
    return _violations(tree, context), tree


def _violations(tree: exp.Expr, context: RuleContext) -> tuple[GuardViolation, ...]:
    too_big = tuple(fits_complexity_budget(tree, context))
    if too_big:
        return too_big
    found = {violation for rule in RULES for violation in rule(tree, context)}
    return tuple(sorted(found, key=_ORDER.index))


def _rejected(violations: tuple[GuardViolation, ...]) -> GuardResult:
    return GuardResult(Verdict.REJECTED, None, violations)
