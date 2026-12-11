"""Guard rules about which relations a statement may read.

A query may read tables of the catalog, CTEs it defines itself, and a tiny
allow-list of table functions that read nothing outside the query. Everything
else, including the string-literal table ``FROM 'file.parquet'``, is refused.
"""

from collections.abc import Iterator

from sqlglot import exp

from vane_agent.domain.guard_paths import looks_like_path
from vane_agent.domain.guard_scope import visible_cte_names
from vane_agent.domain.guard_structure import RuleContext
from vane_agent.domain.names import fold
from vane_agent.domain.results import GuardViolation

ALLOWED_TABLE_FUNCTIONS = frozenset({"range", "generate_series", "unnest"})
"""The only table functions a query may call."""

_MAIN_SCHEMA = "main"
_PLAIN_SOURCES: tuple[type[exp.Expr], ...] = (
    exp.Table,
    exp.Subquery,
    exp.Unnest,
    exp.Values,
    exp.Lateral,
)
_PLAIN_LATERALS: tuple[type[exp.Expr], ...] = (exp.Subquery, exp.Unnest)


def uses_only_allowed_table_functions(
    tree: exp.Expr, _context: RuleContext
) -> tuple[GuardViolation, ...]:
    """Reject every table function except ``range``, ``generate_series`` and ``unnest``.

    A table function is any call in a ``FROM``, ``JOIN`` or ``LATERAL``
    position, however sqlglot models it (a typed node such as ``ReadCSV``, or
    a generic ``Anonymous`` call), with or without a schema qualifier.
    """
    for function in table_function_calls(tree):
        if not _is_allowed_function(function):
            return (GuardViolation.FORBIDDEN_FUNCTION,)
    return ()


def uses_plain_sources(tree: exp.Expr, _context: RuleContext) -> tuple[GuardViolation, ...]:
    """Reject a ``FROM``/``JOIN`` source that is not a table, subquery, ``VALUES`` or ``UNNEST``.

    ``LATERAL`` may only wrap a subquery or ``UNNEST``. Unknown shapes are
    refused instead of guessed at.
    """
    for node in tree.find_all(exp.From, exp.Join):
        if not isinstance(node.this, _PLAIN_SOURCES):
            return (GuardViolation.NOT_A_SELECT,)
    for lateral in tree.find_all(exp.Lateral):
        if not isinstance(lateral.this, _PLAIN_LATERALS):
            return (GuardViolation.NOT_A_SELECT,)
    return ()


def qualifies_tables_only_as_main(
    tree: exp.Expr, _context: RuleContext
) -> tuple[GuardViolation, ...]:
    """Reject a table qualified with a catalog or a schema other than ``main``.

    The snapshot holds every Gold table in ``main``. Other schemas are the
    engine's own (``information_schema``, ``pg_catalog``) or do not exist.
    """
    for table in tree.find_all(exp.Table):
        if table.args.get("catalog") or not _in_main(table) or isinstance(table.this, exp.Dot):
            return (GuardViolation.NON_GOLD_SCHEMA,)
    return ()


def reads_only_catalog_tables(tree: exp.Expr, context: RuleContext) -> tuple[GuardViolation, ...]:
    """Reject a named table that is neither in the catalog nor a visible CTE.

    A name that looks like a path or URL (``FROM '/etc/hostname'`` parses as a
    quoted table name) is external access rather than an unknown table.
    Tables with a bad qualifier are left to
    :func:`qualifies_tables_only_as_main`.
    """
    found: set[GuardViolation] = set()
    for table in _named_tables(tree):
        if _is_readable(table, context):
            continue
        found.add(
            GuardViolation.EXTERNAL_ACCESS
            if looks_like_path(table.name)
            else GuardViolation.UNKNOWN_TABLE
        )
    return tuple(sorted(found))


def table_function_calls(tree: exp.Expr) -> Iterator[exp.Func]:
    """Yield every call in a ``FROM``, ``JOIN`` or ``LATERAL`` position of ``tree``."""
    for table in tree.find_all(exp.Table):
        if isinstance(table.this, exp.Func):
            yield table.this
    for source in tree.find_all(exp.From, exp.Join, exp.Lateral):
        if isinstance(source.this, exp.Func):
            yield source.this


def _is_allowed_function(function: exp.Func) -> bool:
    if isinstance(function, exp.GenerateSeries | exp.Unnest):
        return True
    return isinstance(function, exp.Anonymous) and fold(function.name) in ALLOWED_TABLE_FUNCTIONS


def _in_main(table: exp.Table) -> bool:
    schema = table.args.get("db")
    return schema is None or fold(schema.name) == _MAIN_SCHEMA


def _named_tables(tree: exp.Expr) -> Iterator[exp.Table]:
    for table in tree.find_all(exp.Table):
        if (
            isinstance(table.this, exp.Identifier)
            and not table.args.get("catalog")
            and _in_main(table)
        ):
            yield table


def _is_readable(table: exp.Table, context: RuleContext) -> bool:
    if table.args.get("db") is None and fold(table.name) in visible_cte_names(table):
        return True
    return context.catalog.has_table(table.name)
