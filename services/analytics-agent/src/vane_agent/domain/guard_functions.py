"""Guard rules about the functions a statement calls, by what they reach.

What may be called at all is decided by the allow-list in
:mod:`~vane_agent.domain.guard_calls`. The names known to touch the
filesystem, the network, the process environment, the engine's own state or
sequences, or to run SQL from a string, are refused here as well, so that a
rejection says *why* (external access rather than just an unlisted function)
and so that a mistaken entry in the allow-list is not enough to let them run.
"""

import re

from sqlglot import exp

from vane_agent.domain.guard_paths import looks_like_path
from vane_agent.domain.guard_structure import RuleContext
from vane_agent.domain.names import fold
from vane_agent.domain.results import GuardViolation

MAX_STRING_SIZE = 10_000
"""Largest literal width ``repeat``, ``lpad`` and ``rpad`` may be given."""

_EXTERNAL_PREFIXES = (
    "read_",
    "scan_",
    "parquet_",
    "sniff_",
    "iceberg_",
    "delta_",
    "sqlite_",
    "postgres_",
    "mysql_",
    "st_read",
)
_EXTERNAL_SUFFIXES = ("_scan",)
_EXTERNAL_NAMES = frozenset({"glob", "to_file", "load_extension", "install_extension"})
_FORBIDDEN_PREFIXES = ("duckdb_", "pragma_")
_FORBIDDEN_NAMES = frozenset(
    {
        "getenv",
        "current_setting",
        "getvariable",
        "query",
        "query_table",
        "nextval",
        "currval",
        "write_log",
        "which_secret",
        "checkpoint",
        "force_checkpoint",
        "bar",
    }
)
_BIG_WIDTH = re.compile(r"\d{4,}")


def calls_no_forbidden_function(
    tree: exp.Expr, _context: RuleContext
) -> tuple[GuardViolation, ...]:
    """Reject functions that reach files, the network, the host or nested SQL.

    Names starting with ``read_``, ``scan_``, ``parquet_`` or ``sniff_``, ending
    in ``_scan`` or among ``glob`` and friends are external access; the
    environment, settings, ``duckdb_*`` and ``pragma_*`` catalogue functions,
    ``query``/``query_table`` and sequence functions are forbidden. The name
    is read the same way for sqlglot's typed nodes and its generic ones.
    """
    found: set[GuardViolation] = set()
    for node in tree.find_all(exp.Func):
        name = function_name(node)
        if _is_external(name):
            found.add(GuardViolation.EXTERNAL_ACCESS)
        elif _is_forbidden(name):
            found.add(GuardViolation.FORBIDDEN_FUNCTION)
    return tuple(sorted(found))


def passes_no_path_to_unknown_functions(
    tree: exp.Expr, _context: RuleContext
) -> tuple[GuardViolation, ...]:
    """Reject a function sqlglot does not know when it is handed a path or URL.

    Such a function may be a file reader the name lists do not know yet. Text
    in data comparisons and arguments of known functions is left alone.
    """
    for call in tree.find_all(exp.Anonymous):
        if any(looks_like_path(text) for text in _string_literals(call)):
            return (GuardViolation.EXTERNAL_ACCESS,)
    return ()


def bounds_string_growth(tree: exp.Expr, _context: RuleContext) -> tuple[GuardViolation, ...]:
    """Reject ``repeat``, ``lpad``, ``rpad``, ``printf`` and ``format`` that may build huge strings.

    DuckDB does not charge a single huge string against ``memory_limit``
    (verified on 2.0.1), so the width must be a small literal and a format
    string must be a literal without ``*`` or a four-digit width.
    """
    for node in tree.find_all(exp.Repeat, exp.Pad, exp.Format):
        if not _bounded(node):
            return (GuardViolation.FORBIDDEN_FUNCTION,)
    return ()


def function_name(node: exp.Func) -> str:
    """Return the SQL name of a function call with ASCII letters lowercased.

    DuckDB folds only ASCII when it looks a name up, so ``str.lower`` would make
    a name such as one spelled with the Kelvin sign equal to a built-in here
    while the engine keeps them apart.
    """
    name = node.name if isinstance(node, exp.Anonymous) else node.sql_name()
    return fold(name)


def _is_external(name: str) -> bool:
    return (
        name in _EXTERNAL_NAMES
        or name.startswith(_EXTERNAL_PREFIXES)
        or name.endswith(_EXTERNAL_SUFFIXES)
    )


def _is_forbidden(name: str) -> bool:
    return name in _FORBIDDEN_NAMES or name.startswith(_FORBIDDEN_PREFIXES)


def _string_literals(call: exp.Anonymous) -> list[str]:
    return [str(literal.this) for literal in call.find_all(exp.Literal) if literal.is_string]


def _bounded(node: exp.Expr) -> bool:
    if isinstance(node, exp.Format):
        return _bounded_format(node)
    size = node.args.get("times" if isinstance(node, exp.Repeat) else "expression")
    return _is_small_integer(size)


def _is_small_integer(node: object) -> bool:
    return (
        isinstance(node, exp.Literal)
        and not node.is_string
        and node.name.isdecimal()
        and int(node.name) <= MAX_STRING_SIZE
    )


def _bounded_format(node: exp.Format) -> bool:
    pattern = node.this
    if not (isinstance(pattern, exp.Literal) and pattern.is_string):
        return False
    return "*" not in pattern.name and _BIG_WIDTH.search(pattern.name) is None
