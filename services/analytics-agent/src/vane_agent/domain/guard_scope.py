"""Which common table expressions a table reference can see.

Getting this wrong is a security bug: a name the guard takes for a CTE is
never checked against the catalog, while DuckDB may resolve the same name to
a real table. The rules here are the SQL ones, verified against DuckDB in
the tests: a CTE sees the CTEs defined before it (and itself, in a recursive
``WITH``); the query the ``WITH`` belongs to sees all of them; nothing sees a
CTE declared inside a sibling or a subquery.
"""

from sqlglot import exp

from vane_agent.domain.names import fold


def visible_cte_names(table: exp.Table) -> frozenset[str]:
    """Return the lower-case CTE names an unqualified reference to ``table`` may mean.

    Args:
        table: A table reference inside a parsed statement.

    Returns:
        The names of the CTEs in scope at that reference.

    """
    visible: set[str] = set()
    child: exp.Expr = table
    parent = table.parent
    while parent is not None:
        visible |= _names_visible_through(child, parent)
        child, parent = parent, parent.parent
    return frozenset(visible)


def _names_visible_through(child: exp.Expr, parent: exp.Expr) -> set[str]:
    if isinstance(parent, exp.With):
        return _earlier_names(child, parent)
    with_clause = parent.args.get("with_")
    if isinstance(with_clause, exp.With) and child is not with_clause:
        return {_name(cte) for cte in with_clause.expressions}
    return set()


def _earlier_names(cte: exp.Expr, with_clause: exp.With) -> set[str]:
    names: set[str] = set()
    for sibling in with_clause.expressions:
        if sibling is cte:
            if with_clause.args.get("recursive"):
                names.add(_name(sibling))
            break
        names.add(_name(sibling))
    return names


def _name(cte: exp.Expr) -> str:
    return fold(str(cte.alias))
