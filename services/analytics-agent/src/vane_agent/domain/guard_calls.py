"""Guard rule: a statement may call only functions on a reviewed allow-list.

DuckDB 2.0.1 ships well over a thousand functions, and every release adds
more. Some run SQL handed to them as text (``json_execute_serialized_sql``),
bind it (``json_serialize_plan``), call another function by its name
(``list_aggregate``), read the engine's state (``current_catalog``, ``stats``),
block (``sleep_ms``) or build values the memory limit does not see
(``list_resize``, scalar ``range``). A deny-list has to know all of them in
advance and fails open on the next one; an allow-list fails closed.

The list is written in DuckDB's own names, so it can be checked against
``duckdb_functions()``. A call is judged by the name the engine will be asked
to run, which is the name in the SQL the guard regenerates: sqlglot parses
many functions into typed nodes and writes them back under a canonical name
(``ifnull`` becomes ``COALESCE``), and that canonical name is what is checked.
Typed nodes that are written back as syntax rather than as a call (``CASE``,
``[1, 2]``, ``CURRENT_DATE``) are allowed by node type.

Table functions in ``FROM`` are judged by
:func:`~vane_agent.domain.guard_tables.uses_only_allowed_table_functions`,
not here. A call written as a method (``'x'.repeat(3)``) or with a schema
(``main.repeat('x', 3)``) is refused: the receiver is a hidden first argument
that rules reading the arguments would miss.
"""

from sqlglot import Token, TokenType, exp
from sqlglot.dialects.dialect import Dialect

from vane_agent.domain.guard_parse import DIALECT
from vane_agent.domain.guard_structure import RuleContext
from vane_agent.domain.guard_tables import table_function_calls
from vane_agent.domain.names import fold
from vane_agent.domain.results import GuardViolation

_AGGREGATES = frozenset(
    {
        "any_value",
        "approx_count_distinct",
        "approx_quantile",
        "arbitrary",
        "arg_max",
        "arg_min",
        "argmax",
        "argmin",
        "array_agg",
        "avg",
        "bit_and",
        "bit_or",
        "bit_xor",
        "bool_and",
        "bool_or",
        "corr",
        "count",
        "count_if",
        "countif",
        "covar_pop",
        "covar_samp",
        "entropy",
        "first",
        "geomean",
        "geometric_mean",
        "group_concat",
        "histogram",
        "kurtosis",
        "kurtosis_pop",
        "last",
        "list",
        "listagg",
        "mad",
        "max",
        "max_by",
        "mean",
        "median",
        "min",
        "min_by",
        "mode",
        "product",
        "quantile",
        "quantile_cont",
        "quantile_disc",
        "regr_avgx",
        "regr_avgy",
        "regr_count",
        "regr_intercept",
        "regr_r2",
        "regr_slope",
        "regr_sxx",
        "regr_sxy",
        "regr_syy",
        "sem",
        "skewness",
        "stddev",
        "stddev_pop",
        "stddev_samp",
        "string_agg",
        "sum",
        "var_pop",
        "var_samp",
        "variance",
        "weighted_avg",
    }
)
_WINDOWS = frozenset(
    {
        "cume_dist",
        "dense_rank",
        "first_value",
        "lag",
        "last_value",
        "lead",
        "nth_value",
        "ntile",
        "percent_rank",
        "rank",
        "row_number",
    }
)
_LOGIC_AND_CASTS = frozenset(
    {"cast", "coalesce", "exists", "greatest", "if", "least", "nullif", "try_cast"}
)
_NUMBERS = frozenset(
    {
        "abs",
        "acos",
        "asin",
        "atan",
        "atan2",
        "cbrt",
        "ceil",
        "ceiling",
        "cos",
        "cot",
        "degrees",
        "even",
        "exp",
        "floor",
        "fmod",
        "gcd",
        "isfinite",
        "isinf",
        "isnan",
        "lcm",
        "ln",
        "log",
        "log10",
        "log2",
        "mod",
        "pi",
        "pow",
        "power",
        "radians",
        "random",
        "round",
        "round_even",
        "sign",
        "sin",
        "sqrt",
        "tan",
        "trunc",
    }
)
_TEXT = frozenset(
    {
        "ascii",
        "char_length",
        "character_length",
        "chr",
        "concat",
        "concat_ws",
        "contains",
        "ends_with",
        "format",
        "hash",
        "ilike_escape",
        "instr",
        "jaccard",
        "jaro_similarity",
        "jaro_winkler_similarity",
        "lcase",
        "left",
        "len",
        "length",
        "levenshtein",
        "like_escape",
        "lower",
        "lpad",
        "ltrim",
        "md5",
        "position",
        "prefix",
        "printf",
        "regexp_extract",
        "regexp_full_match",
        "regexp_matches",
        "regexp_replace",
        "repeat",
        "replace",
        "reverse",
        "right",
        "rpad",
        "rtrim",
        "sha256",
        "split_part",
        "starts_with",
        "str_split",
        "string_split",
        "strip_accents",
        "strlen",
        "strpos",
        "substr",
        "substring",
        "suffix",
        "translate",
        "trim",
        "ucase",
        "unicode",
        "upper",
        "uuid",
    }
)
_TIME = frozenset(
    {
        "age",
        "century",
        "current_date",
        "current_timestamp",
        "date_add",
        "date_diff",
        "date_part",
        "date_sub",
        "date_trunc",
        "datediff",
        "datepart",
        "datesub",
        "datetrunc",
        "day",
        "dayname",
        "dayofmonth",
        "dayofweek",
        "dayofyear",
        "decade",
        "epoch",
        "epoch_ms",
        "epoch_ns",
        "epoch_us",
        "extract",
        "hour",
        "isodow",
        "isoyear",
        "last_day",
        "make_date",
        "make_time",
        "make_timestamp",
        "microsecond",
        "millisecond",
        "minute",
        "month",
        "monthname",
        "now",
        "quarter",
        "second",
        "strftime",
        "strptime",
        "time_bucket",
        "to_days",
        "to_hours",
        "to_minutes",
        "to_months",
        "to_seconds",
        "to_timestamp",
        "to_weeks",
        "to_years",
        "today",
        "try_strptime",
        "week",
        "weekday",
        "weekofyear",
        "year",
        "yearweek",
    }
)
_LISTS_AND_STRUCTS = frozenset(
    {
        "array_contains",
        "array_extract",
        "array_filter",
        "array_has",
        "array_length",
        "array_reverse_sort",
        "array_slice",
        "array_sort",
        "array_transform",
        "list_avg",
        "list_contains",
        "list_count",
        "list_distinct",
        "list_element",
        "list_extract",
        "list_filter",
        "list_has",
        "list_has_all",
        "list_has_any",
        "list_max",
        "list_min",
        "list_position",
        "list_reverse_sort",
        "list_slice",
        "list_sort",
        "list_sum",
        "list_transform",
        "list_unique",
        "list_value",
        "struct_extract",
        "struct_pack",
        "unnest",
    }
)

APPROVED_FUNCTIONS: frozenset[str] = (
    _AGGREGATES | _WINDOWS | _LOGIC_AND_CASTS | _NUMBERS | _TEXT | _TIME | _LISTS_AND_STRUCTS
)
"""DuckDB names of the functions a query may call, in DuckDB's lower case."""

APPROVED_SYNTAX: tuple[type[exp.Func], ...] = (
    exp.And,
    exp.Array,
    exp.ArrayOverlaps,
    exp.Case,
    exp.Collate,
    exp.CurrentDate,
    exp.CurrentTimestamp,
    exp.DateAdd,
    exp.DateSub,
    exp.If,
    exp.Or,
    exp.Struct,
)
"""Typed nodes that are written back as syntax, not as a call by name."""

_DUCKDB = Dialect.get_or_raise(DIALECT)


def calls_only_approved_functions(
    tree: exp.Expr, _context: RuleContext
) -> tuple[GuardViolation, ...]:
    """Reject a call to anything not on :data:`APPROVED_FUNCTIONS`, and method-style calls."""
    in_from = {id(call) for call in table_function_calls(tree)}
    for node in tree.find_all(exp.Func):
        if id(node) not in in_from and not is_approved(node):
            return (GuardViolation.FORBIDDEN_FUNCTION,)
    if any(isinstance(dot.expression, exp.Func) for dot in tree.find_all(exp.Dot)):
        return (GuardViolation.FORBIDDEN_FUNCTION,)
    return ()


def is_approved(node: exp.Func) -> bool:
    """Whether the call ``node`` stands for may run.

    Args:
        node: A function node of a parsed statement.

    Returns:
        ``True`` when the engine name of the call is approved, or the node is
        approved syntax.

    """
    name = engine_name(node)
    if name is None:
        return isinstance(node, APPROVED_SYNTAX)
    return name in APPROVED_FUNCTIONS


def engine_name(node: exp.Func) -> str | None:
    """Return the name DuckDB will be asked to call for ``node``, ASCII-folded.

    Args:
        node: A function node of a parsed statement.

    Returns:
        The name of the call the regenerated SQL makes, or ``None`` when the
        node is not written back as one call (``CASE ...``, ``[1, 2]``,
        ``a ->> 'k'``).

    """
    if isinstance(node, exp.Anonymous):
        return fold(node.name)
    tokens = _DUCKDB.tokenize(node.sql(_DUCKDB, comments=False))
    if len(tokens) > 1 and tokens[1].token_type is TokenType.L_PAREN and _closed_at_end(tokens):
        return fold(tokens[0].text)
    return None


def _closed_at_end(tokens: list[Token]) -> bool:
    """Whether the parenthesis opened at ``tokens[1]`` is closed by the last token, not before."""
    depth = 0
    for index, token in enumerate(tokens[1:], start=1):
        depth += _DEPTH.get(token.token_type, 0)
        if depth == 0:
            return index == len(tokens) - 1
    return False


_DEPTH = {TokenType.L_PAREN: 1, TokenType.R_PAREN: -1}
