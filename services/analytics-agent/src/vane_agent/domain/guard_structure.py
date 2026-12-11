"""Guard rules about the shape of a statement, not the names in it.

Every rule is a small function ``(tree, context) -> violations``. A rule only
reports what it is responsible for, so each can be tested alone and the guard
is just their union.
"""

from collections.abc import Collection
from dataclasses import dataclass

from sqlglot import exp

from vane_agent.domain.catalog import Catalog
from vane_agent.domain.results import GuardViolation

_WRITE_NODES: tuple[type[exp.Expr], ...] = (
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Merge,
    exp.Create,
    exp.Drop,
    exp.Alter,
    exp.Copy,
    exp.Attach,
    exp.Detach,
    exp.Install,
    exp.Pragma,
    exp.Set,
    exp.SetItem,
    exp.Use,
    exp.TruncateTable,
    exp.Comment,
    exp.Transaction,
    exp.Commit,
    exp.Rollback,
    exp.Into,
    exp.Returning,
    exp.Execute,
    exp.Analyze,
    exp.Cache,
    exp.Uncache,
    exp.LoadData,
    exp.Kill,
    exp.Grant,
    exp.Revoke,
    exp.Refresh,
    exp.Declare,
)
_QUERY_NODES: tuple[type[exp.Expr], ...] = (exp.Select, exp.SetOperation)
_NESTABLE_NODES: tuple[type[exp.Expr], ...] = (*_QUERY_NODES, exp.Subquery, exp.Values)

_SELECT_CLAUSES = frozenset(
    {
        "expressions",
        "from_",
        "joins",
        "where",
        "group",
        "having",
        "qualify",
        "order",
        "limit",
        "offset",
        "distinct",
        "with_",
        "windows",
        "laterals",
        "sample",
        "kind",
        "operation_modifiers",
        "into",  # reported as a write by has_no_write_nodes
    }
)
_SET_OPERATION_CLAUSES = frozenset(
    {"this", "expression", "distinct", "by_name", "side", "kind", "on", "limit", "offset"}
    | {"order", "with_"}
)
_TABLE_CLAUSES = frozenset({"this", "db", "catalog", "alias", "pivots", "sample"})
_SUBQUERY_CLAUSES = frozenset(
    {"this", "alias", "order", "limit", "offset", "with_", "pivots", "sample"}
)
_PLAIN_CLAUSES: dict[type[exp.Expr], frozenset[str]] = {
    exp.Select: _SELECT_CLAUSES,
    exp.SetOperation: _SET_OPERATION_CLAUSES,
    exp.Table: _TABLE_CLAUSES,
    exp.Subquery: _SUBQUERY_CLAUSES,
}


@dataclass(frozen=True, slots=True)
class RuleContext:
    """What the rules may consult besides the tree.

    Attributes:
        catalog: The tables a query may read.
        max_nodes: Largest syntax tree the guard accepts.

    """

    catalog: Catalog
    max_nodes: int


def fits_complexity_budget(tree: exp.Expr, context: RuleContext) -> tuple[GuardViolation, ...]:
    """Reject trees with more than ``context.max_nodes`` nodes."""
    size = sum(1 for _ in tree.walk())
    return (GuardViolation.TOO_COMPLEX,) if size > context.max_nodes else ()


def is_a_query(tree: exp.Expr, _context: RuleContext) -> tuple[GuardViolation, ...]:
    """Reject a statement that is not a SELECT or a set operation over SELECTs.

    Writes and DDL are left to :func:`has_no_write_nodes`, so each statement
    gets one reason. Anything else sqlglot parsed, including its generic
    ``Command`` fallback, is not a SELECT.
    """
    if _is_query(tree) or isinstance(tree, _WRITE_NODES):
        return ()
    return (GuardViolation.NOT_A_SELECT,)


def has_no_write_nodes(tree: exp.Expr, _context: RuleContext) -> tuple[GuardViolation, ...]:
    """Reject DML, DDL, ``COPY``, ``ATTACH``, ``SET`` and friends anywhere in the tree.

    A write can hide in a CTE (``WITH a AS (DELETE ... RETURNING *)``) or in
    ``SELECT ... INTO``, so the whole tree is searched.
    """
    return (GuardViolation.WRITE_OR_DDL,) if tree.find(*_WRITE_NODES) else ()


def nests_only_queries(tree: exp.Expr, _context: RuleContext) -> tuple[GuardViolation, ...]:
    """Reject a subquery or CTE whose body is not a query (``(PIVOT ...)``, ``(DESCRIBE ...)``)."""
    for node in tree.find_all(exp.Subquery, exp.CTE):
        if not isinstance(node.this, _NESTABLE_NODES):
            return (GuardViolation.NOT_A_SELECT,)
    return ()


def uses_only_plain_clauses(tree: exp.Expr, _context: RuleContext) -> tuple[GuardViolation, ...]:
    """Reject clauses outside plain analytics: time travel, locking, hints, settings.

    Each of ``SELECT``, set operations, table references and subqueries has a
    list of clauses it may carry; anything else set on the node is refused
    instead of guessed at.
    """
    for node in tree.walk():
        allowed = _allowed_clauses(node)
        if allowed is not None and _unexpected_clauses(node, allowed):
            return (GuardViolation.NOT_A_SELECT,)
    return ()


def selects_something(tree: exp.Expr, _context: RuleContext) -> tuple[GuardViolation, ...]:
    """Reject a ``SELECT`` with an empty select list."""
    for node in tree.find_all(exp.Select):
        if not node.expressions:
            return (GuardViolation.NOT_A_SELECT,)
    return ()


def _is_query(tree: exp.Expr) -> bool:
    if isinstance(tree, exp.Subquery):
        return _is_query(tree.this)
    return isinstance(tree, _QUERY_NODES)


def _allowed_clauses(node: exp.Expr) -> frozenset[str] | None:
    for kind, allowed in _PLAIN_CLAUSES.items():
        if isinstance(node, kind):
            return allowed
    return None


def _unexpected_clauses(node: exp.Expr, allowed: Collection[str]) -> bool:
    return any(value and key not in allowed for key, value in node.args.items())
