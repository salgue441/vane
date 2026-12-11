"""Extra help for the repair step, worked out from the catalog."""

import re

from vane_agent.domain.catalog import Catalog
from vane_agent.domain.names import fold

_MISSING_COLUMN = re.compile(r'(?:Referenced column|does not have a column named) "([^"]+)"')
_ASKED_TABLE = re.compile(r'Table "([^"]+)" does not have a column')


def column_hint(message: str, catalog: Catalog) -> str:
    """Say where a column the engine could not find is, and what was there instead.

    Args:
        message: The engine's error.
        catalog: The tables of the snapshot.

    Returns:
        Sentences listing the columns of the table that was asked, when the
        error names one, and the tables that do have the column. Empty when
        the error is about something else.

    """
    found = _MISSING_COLUMN.search(message)
    if found is None:
        return ""
    wanted = fold(found.group(1))
    sentences = []
    asked = _ASKED_TABLE.search(message)
    # The name may be an alias of the query, which the catalog does not know.
    if asked and (table := _table_named(catalog, asked.group(1))):
        columns = ", ".join(column.name for column in catalog.table(table).columns)
        sentences.append(f"The columns of {table} are: {columns}.")
    holders = sorted(
        table.name
        for table in catalog.tables.values()
        if any(fold(column.name) == wanted for column in table.columns)
    )
    if holders:
        sentences.append(f'"{found.group(1)}" is a column of: {", ".join(holders)}.')
    return " ".join(sentences)


def _table_named(catalog: Catalog, name: str) -> str | None:
    return next((known for known in catalog.tables if fold(known) == fold(name)), None)
