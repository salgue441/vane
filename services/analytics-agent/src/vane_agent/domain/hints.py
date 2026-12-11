"""Extra help for the repair step, worked out from the catalog."""

import re

from vane_agent.domain.catalog import Catalog
from vane_agent.domain.names import fold

_MISSING_COLUMN = re.compile(r'(?:Referenced column|does not have a column named) "([^"]+)"')


def column_hint(message: str, catalog: Catalog) -> str:
    """Say where a column the engine could not find actually is.

    Args:
        message: The engine's error.
        catalog: The tables of the snapshot.

    Returns:
        A sentence naming the tables that have the column, or an empty string
        when the error is about something else or no table has it.

    """
    found = _MISSING_COLUMN.search(message)
    if found is None:
        return ""
    wanted = fold(found.group(1))
    tables = sorted(
        table.name
        for table in catalog.tables.values()
        if any(fold(column.name) == wanted for column in table.columns)
    )
    return f'"{found.group(1)}" is a column of: {", ".join(tables)}.' if tables else ""
