"""Row limits: every statement the guard lets through is bounded."""

from sqlglot import exp

from vane_agent.domain.guard_structure import RuleContext
from vane_agent.domain.results import GuardViolation


def outermost_query(tree: exp.Expr) -> exp.Expr:
    """Return the query whose row count the caller sees.

    Parentheses around the whole statement carry nothing and are looked
    through; parentheses with their own ``ORDER BY``/``LIMIT`` are the query.
    """
    if isinstance(tree, exp.Subquery) and _is_bare(tree):
        return outermost_query(tree.this)
    return tree


def limits_are_plain_integers(tree: exp.Expr, _context: RuleContext) -> tuple[GuardViolation, ...]:
    """Reject an outermost ``LIMIT`` or ``OFFSET`` that is not an integer literal.

    A subquery, arithmetic, a parameter, a percentage, ``LIMIT ALL`` or
    ``FETCH FIRST`` cannot be capped by comparing a number, so they are
    refused rather than evaluated.
    """
    top = outermost_query(tree)
    limit, offset = top.args.get("limit"), top.args.get("offset")
    if limit is not None and _limit_value(limit) is None:
        return (GuardViolation.INVALID_LIMIT,)
    if offset is not None and not _is_integer(offset.expression):
        return (GuardViolation.INVALID_LIMIT,)
    return ()


def apply_limit(tree: exp.Expr, *, default_limit: int, max_limit: int) -> exp.Expr:
    """Bound the outermost query's rows.

    Call it only after :func:`limits_are_plain_integers` found nothing.

    Args:
        tree: A statement; it is modified in place.
        default_limit: The limit added when there is none.
        max_limit: The largest limit left standing; bigger ones are lowered.

    Returns:
        The statement with parentheses around the whole query removed.

    """
    top = outermost_query(tree)
    limit = top.args.get("limit")
    wanted = default_limit if limit is None else min(_limit_value(limit) or 0, max_limit)
    top.set("limit", exp.Limit(expression=exp.Literal.number(wanted)))
    return top


def _is_bare(subquery: exp.Subquery) -> bool:
    return not any(value for key, value in subquery.args.items() if key != "this")


def _is_integer(node: exp.Expr | None) -> bool:
    return isinstance(node, exp.Literal) and not node.is_string and node.name.isdecimal()


def _limit_value(limit: exp.Expr) -> int | None:
    if not isinstance(limit, exp.Limit) or limit.args.get("limit_options"):
        return None
    amount = limit.expression
    return int(amount.name) if _is_integer(amount) else None
