"""Guard rule: bound how wide the values a statement builds row by row can get.

DuckDB's ``memory_limit`` covers what its operators keep: hash tables, sorts,
aggregate states, materialised CTEs. It does not cover the strings and lists
an expression builds for the vector of 2048 rows it evaluates at once
(measured on 2.0.1 in ``test_sandbox_memory``). Under a 16 MB limit
``repeat('x', 40000000)`` succeeds, ``a || a AS b, b || b AS c, ...`` doubles
a value per alias, and so does a chain of CTEs.

So the guard estimates, without running anything, an upper bound on the width
in characters of every expression that builds a value (``||``, ``concat``,
``repeat``, ``lpad``, ``printf``, ``replace``, list and struct literals, ...)
and refuses a statement whose estimates add up to more than
:data:`MAX_ROW_WIDTH`. One assumption underlies the bound: a column of a
catalog table holds at most :data:`COLUMN_WIDTH` characters. The Gold tables
are ours (codes, names, numbers), so that is a statement about trusted data.

A name is followed to every place the statement defines it (select-list
aliases, CTE and subquery columns, table aliases, lambda and comprehension
variables), in any scope: a name defined twice is as wide as its widest
definition. A name the statement does not define and the catalog does not
know (an engine-made column name such as ``col0``, a struct field, ``*``) is
unbounded, so it may not be fed to a value-building call. Recursion that keeps
widening a name makes it unbounded, and so is the result of an aggregate that
collects rows (``string_agg``, ``list``): the memory limit sees it being built,
but not the copies a per-row function makes of it once a window or a scalar
subquery has handed it to every row. So no call may work on an unbounded value.

A lambda or comprehension body runs once per list element, so it may not build
values, nor be wider than :data:`SCALAR_WIDTH` apart from its own parameters.
An element of a list or struct literal counts as at least
:data:`ENTRY_WIDTH`, which bounds the element count of a list by its width.
"""

import math
import re
from collections import ChainMap
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, field

from sqlglot import exp

from vane_agent.domain.catalog import Catalog
from vane_agent.domain.guard_structure import RuleContext
from vane_agent.domain.names import fold
from vane_agent.domain.results import GuardViolation

MAX_ROW_WIDTH = 10_000
"""Most characters the value-building expressions of one row may add up to."""

COLUMN_WIDTH = 100
"""Assumed widest value of a catalog column, in characters."""

SCALAR_WIDTH = 40
"""Width of a number, date, boolean or ``NULL`` written out."""

ENTRY_WIDTH = 16
"""Bytes DuckDB spends on one list or struct entry, however small its value."""

UNBOUNDED = math.inf

_STRFTIME_GROWTH = 16
"""Most characters one character of a ``strftime`` pattern turns into (``%B``, ``%Z``)."""

_SPLIT_GROWTH = 17
"""A split into one-character strings: a 16-byte list entry plus the character, per character."""

_MAX_ROUNDS = 32
_BIG_WIDTH = re.compile(r"\d{4,}")
_NESTED_FIELD = re.compile(r"\{[^}]*\{")
_DIGITS = re.compile(r"\d+")

_CHAINS: tuple[type[exp.Expr], ...] = (exp.DPipe, exp.Concat)
_ENTRIES: tuple[type[exp.Expr], ...] = (exp.Array, exp.Struct)
_GROWTH: tuple[type[exp.Expr], ...] = (
    *_CHAINS,
    *_ENTRIES,
    exp.ConcatWs,
    exp.Format,
    exp.Pad,
    exp.RegexpExtract,
    exp.RegexpReplace,
    exp.Repeat,
    exp.Replace,
    exp.Split,
    exp.TimeToStr,
)
_COLLECTING: tuple[type[exp.Expr], ...] = (exp.ArrayAgg, exp.GroupConcat)
_COLLECTING_NAMES = frozenset({"histogram"})
_UNKNOWN: tuple[type[exp.Expr], ...] = (
    *_COLLECTING,
    exp.Columns,
    exp.PositionalColumn,
    exp.Star,
)
"""Collected aggregates, ``*`` and ``COLUMNS``: their width is not known from the statement."""
_SCALARS: tuple[type[exp.Expr], ...] = (
    exp.Binary,
    exp.Unary,
    exp.Predicate,
    exp.Null,
    exp.Boolean,
    exp.Interval,
    exp.Count,
    exp.Exists,
)
_PASS_THROUGH: tuple[type[exp.Expr], ...] = (exp.Paren, exp.Dot, exp.Alias, exp.Subquery)


def bounds_value_growth(tree: exp.Expr, context: RuleContext) -> tuple[GuardViolation, ...]:
    """Reject a statement whose value-building expressions may exceed :data:`MAX_ROW_WIDTH`.

    Also reject a call on a value of unbounded width, and a lambda or
    comprehension body that builds values or is wider than a scalar.
    """
    names = name_widths(tree, context.catalog)
    estimate = _Estimate(names)
    if _grows_per_element(tree, names) or _works_on_unbounded(tree, estimate):
        return (GuardViolation.FORBIDDEN_FUNCTION,)
    total = estimate.total(_budgeted(tree))
    return () if total <= MAX_ROW_WIDTH else (GuardViolation.FORBIDDEN_FUNCTION,)


def name_widths(tree: exp.Expr, catalog: Catalog) -> dict[str, float]:
    """Return the widest value each name in ``tree`` may hold, by ASCII-folded name.

    Args:
        tree: A parsed statement.
        catalog: The tables a query may read; their columns are :data:`COLUMN_WIDTH` wide.

    Returns:
        Widths of catalog columns and tables and of every name the statement
        defines; a name that is still widening after the last round is
        :data:`UNBOUNDED`.

    """
    widths = _catalog_widths(catalog)
    definitions = list(_definitions(tree))
    for name, _ in definitions:
        widths.setdefault(name, 0)
    widening = _settle(definitions, widths)
    if widening:
        widths.update(dict.fromkeys(widening, UNBOUNDED))
        widths.update(dict.fromkeys(_settle(definitions, widths), UNBOUNDED))
    return widths


def _settle(definitions: list[tuple[str, exp.Expr]], widths: dict[str, float]) -> set[str]:
    """Widen names until nothing changes; return the names still changing after the last round."""
    changed: set[str] = set()
    for _ in range(_MAX_ROUNDS):
        changed = _sweep(definitions, widths)
        if not changed:
            break
    return changed


def _sweep(definitions: list[tuple[str, exp.Expr]], widths: dict[str, float]) -> set[str]:
    estimate = _Estimate(widths)
    changed: set[str] = set()
    for name, source in definitions:
        width = estimate.width(source)
        if width > widths[name]:
            widths[name] = width if width <= MAX_ROW_WIDTH else UNBOUNDED
            changed.add(name)
    return changed


def _catalog_widths(catalog: Catalog) -> dict[str, float]:
    widths: dict[str, float] = {}
    for table in catalog.tables.values():
        row = COLUMN_WIDTH * max(1, len(table.columns))
        widths[fold(table.name)] = max(row, widths.get(fold(table.name), 0))
        widths.update(dict.fromkeys((fold(column.name) for column in table.columns), COLUMN_WIDTH))
    return widths


def _definitions(tree: exp.Expr) -> Iterator[tuple[str, exp.Expr]]:
    for alias in tree.find_all(exp.Alias):
        yield fold(alias.alias), alias.this
    for table_alias in tree.find_all(exp.TableAlias):
        source = table_alias.parent
        if source is not None:
            names = [table_alias.args.get("this"), *table_alias.columns]
            yield from ((fold(name.name), source) for name in names if name is not None)
    for lambda_ in tree.find_all(exp.Lambda):
        host = _first_argument(lambda_.parent)
        yield from ((fold(name.name), host) for name in lambda_.expressions if host is not None)
    for comprehension in tree.find_all(exp.Comprehension):
        variable, iterator = comprehension.expression, comprehension.args.get("iterator")
        if isinstance(variable, exp.Expr) and isinstance(iterator, exp.Expr):
            yield fold(variable.name), iterator


def _first_argument(call: exp.Expr | None) -> exp.Expr | None:
    if call is None:
        return None
    if isinstance(call.this, exp.Expr):
        return call.this
    return call.expressions[0] if call.expressions else None


def _grows_per_element(tree: exp.Expr, names: Mapping[str, float]) -> bool:
    for scope in tree.find_all(exp.Lambda, exp.Comprehension):
        if any(_builds_values(node) for node in scope.this.walk()):
            return True
        own = dict.fromkeys(_parameters(scope), 0.0)
        if _Estimate(ChainMap(own, dict(names))).width(scope.this) > SCALAR_WIDTH:
            return True
    return False


def _parameters(scope: exp.Expr) -> Iterator[str]:
    variables = scope.expressions if isinstance(scope, exp.Lambda) else [scope.expression]
    return (fold(variable.name) for variable in variables if isinstance(variable, exp.Expr))


def _works_on_unbounded(tree: exp.Expr, estimate: "_Estimate") -> bool:
    """Whether a call, a subscript or a field access may work on an unbounded value.

    Collecting aggregates are exempt: the memory limit sees them being built.
    """
    return any(
        estimate.width(node) == UNBOUNDED
        for node in tree.find_all(exp.Func, exp.Bracket, exp.Dot)
        if not (isinstance(node, _COLLECTING) or _is_collecting(node))
    )


def _budgeted(tree: exp.Expr) -> Iterator[exp.Expr]:
    """Yield every value-building node, a chain such as ``a || b || c`` once, as a whole."""
    for node in tree.walk():
        if _builds_values(node) and not _continues_chain(node):
            yield node


def _builds_values(node: exp.Expr) -> bool:
    if isinstance(node, _GROWTH):
        return True
    return isinstance(node, exp.Anonymous) and fold(node.name) in _GROWTH_NAMES


def _continues_chain(node: exp.Expr) -> bool:
    parent = node.parent
    while isinstance(parent, exp.Paren):
        parent = parent.parent
    return isinstance(node, _CHAINS) and isinstance(parent, _CHAINS)


_GROWTH_NAMES = frozenset(
    {
        "concat",
        "concat_ws",
        "format",
        "list_value",
        "lpad",
        "printf",
        "regexp_replace",
        "repeat",
        "replace",
        "rpad",
        "str_split",
        "strftime",
        "string_split",
        "struct_pack",
    }
)
"""Value-building calls; sqlglot normally parses them into the typed nodes above."""


@dataclass(slots=True)
class _Estimate:
    """Upper bounds on widths, given the widths of names."""

    names: Mapping[str, float]
    _seen: dict[int, float] = field(default_factory=dict)

    def width(self, node: exp.Expr | None) -> float:
        """Return the most characters ``node`` may evaluate to in one row."""
        if node is None:
            return 0
        key = id(node)
        if key not in self._seen:
            self._seen[key] = self._measure(node)
        return self._seen[key]

    def total(self, nodes: Iterable[exp.Expr]) -> float:
        """Return the sum of the widths of ``nodes``."""
        return sum((self.width(node) for node in nodes), 0.0)

    def _measure(self, node: exp.Expr) -> float:
        if isinstance(node, exp.Literal):
            return len(str(node.this)) if node.is_string else SCALAR_WIDTH
        if isinstance(node, exp.Column):
            return self.names.get(fold(node.name), UNBOUNDED)
        if isinstance(node, _GROWTH) or _builds_values(node):
            return self._growth(node)
        return self._other(node)

    def _other(self, node: exp.Expr) -> float:
        if _is_collecting(node):
            return UNBOUNDED
        for kinds, measure in _OTHER_MEASURES:
            if isinstance(node, kinds):
                return measure(self, node)
        return self.total(node.iter_expressions())

    def unknown(self, _node: exp.Expr) -> float:
        return UNBOUNDED

    def scalar(self, _node: exp.Expr) -> float:
        return SCALAR_WIDTH

    def inner(self, node: exp.Expr) -> float:
        return self.width(node.this)

    def value(self, node: exp.Expr) -> float:
        return self.width(node.expression)

    def cast(self, node: exp.Expr) -> float:
        """Return the width of a cast: a list as text adds brackets, quotes and separators."""
        return _product(3, self.width(node.this)) + SCALAR_WIDTH

    def select(self, node: exp.Expr) -> float:
        return self.total(node.expressions)

    def branches(self, node: exp.Expr) -> float:
        """Return the width of the widest branch of a ``CASE`` or ``IF``, not its conditions."""
        if isinstance(node, exp.If):
            return max(self.width(node.args.get("true")), self.width(node.args.get("false")))
        return max([self.width(node.args.get("default")), *map(self.width, node.args["ifs"])])

    def table(self, table: exp.Expr) -> float:
        """Return the width of a call in ``FROM``, or of a whole row of a named table."""
        if isinstance(table.this, exp.Func):
            return self.width(table.this)
        return self.names.get(fold(table.name), UNBOUNDED)

    def _growth(self, node: exp.Expr) -> float:
        if isinstance(node, _CHAINS):
            return self.total(node.iter_expressions())
        if isinstance(node, _ENTRIES):
            return sum((max(ENTRY_WIDTH, self.width(item)) for item in node.expressions), 0.0)
        measure = _GROWTH_MEASURES.get(type(node))
        return UNBOUNDED if measure is None else measure(self, node)

    def concat_ws(self, node: exp.Expr) -> float:
        if not node.expressions:
            return 0
        separator, *parts = node.expressions
        return self.total(parts) + _product(self.width(separator), len(parts))

    def repeat(self, node: exp.Expr) -> float:
        return _product(self.width(node.this), _integer(node.args.get("times")))

    def pad(self, node: exp.Expr) -> float:
        return _integer(node.expression)

    def replace(self, node: exp.Expr) -> float:
        return _product(self.width(node.this), max(1, self.width(node.args.get("replacement"))))

    def extract(self, node: exp.Expr) -> float:
        """Return the width of a match, once per group name, each a struct entry.

        Group names may only be a literal list of string literals; any other
        list of names has a length the statement does not show.
        """
        copies = _group_count(node.args.get("group"))
        return _product(self.width(node.this) + ENTRY_WIDTH, copies)

    def split(self, node: exp.Expr) -> float:
        return _product(_SPLIT_GROWTH, self.width(node.this))

    def strftime(self, node: exp.Expr) -> float:
        arguments = [node.this, node.args.get("format")]
        patterns = [a for a in arguments if isinstance(a, exp.Literal) and a.is_string]
        pattern = patterns if len(patterns) == 1 else arguments
        return _product(_STRFTIME_GROWTH, max(self.width(argument) for argument in pattern))

    def format(self, node: exp.Expr) -> float:
        pattern = node.this
        if not (isinstance(pattern, exp.Literal) and pattern.is_string):
            return UNBOUNDED
        text = str(pattern.this)
        if "*" in text or _BIG_WIDTH.search(text) or _NESTED_FIELD.search(text):
            return UNBOUNDED
        fields = text.count("%") + text.count("{")
        widest = max((self.width(argument) for argument in node.expressions), default=0)
        return len(text) + _product(fields, widest) + sum(int(run) for run in _DIGITS.findall(text))


_Measure = Callable[[_Estimate, exp.Expr], float]
_OTHER_MEASURES: tuple[tuple[tuple[type[exp.Expr], ...], _Measure], ...] = (
    (_UNKNOWN, _Estimate.unknown),
    (_PASS_THROUGH, _Estimate.inner),
    ((exp.PropertyEQ,), _Estimate.value),
    ((exp.Table,), _Estimate.table),
    (_SCALARS, _Estimate.scalar),
    ((exp.Cast,), _Estimate.cast),
    ((exp.Select,), _Estimate.select),
    ((exp.Case, exp.If), _Estimate.branches),
)
"""How to measure what builds no values; the first match wins (``Dot`` is also a ``Binary``)."""

_GROWTH_MEASURES: dict[type[exp.Expr], _Measure] = {
    exp.ConcatWs: _Estimate.concat_ws,
    exp.Format: _Estimate.format,
    exp.Pad: _Estimate.pad,
    exp.RegexpExtract: _Estimate.extract,
    exp.RegexpReplace: _Estimate.replace,
    exp.Repeat: _Estimate.repeat,
    exp.Replace: _Estimate.replace,
    exp.Split: _Estimate.split,
    exp.TimeToStr: _Estimate.strftime,
}


def _group_count(group: exp.Expr | None) -> float:
    """Return how many values ``regexp_extract`` returns for its group argument."""
    if group is None or _integer(group) != UNBOUNDED:
        return 1
    if isinstance(group, exp.Array) and all(_is_text(name) for name in group.expressions):
        return max(1, len(group.expressions))
    return UNBOUNDED


def _is_text(node: exp.Expr) -> bool:
    return isinstance(node, exp.Literal) and node.is_string


def _is_collecting(node: exp.Expr) -> bool:
    return isinstance(node, exp.Anonymous) and fold(node.name) in _COLLECTING_NAMES


def _integer(node: object) -> float:
    """Return the value of a plain non-negative integer literal; anything else is unbounded.

    A value over the budget is unbounded too: Python integers have no size limit,
    and one too big for a float would make the arithmetic raise.
    """
    if isinstance(node, exp.Literal) and not node.is_string and node.name.isdecimal():
        value = int(node.name)
        return float(value) if value <= MAX_ROW_WIDTH else UNBOUNDED
    return UNBOUNDED


def _product(width: float, factor: float) -> float:
    """Multiply widths so that nothing times unbounded is nothing, never ``nan``."""
    return 0 if width == 0 or factor == 0 else width * factor
