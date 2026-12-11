"""Checkpoints in a SQLite file, so a question can wait across a restart."""

import sqlite3
from pathlib import Path

from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.checkpoint.sqlite import SqliteSaver

# The only classes a checkpoint may bring back to life.
_STATE_TYPES = [
    ("vane_agent.domain.answer", "Answer"),
    ("vane_agent.domain.answer", "Caveat"),
    ("vane_agent.domain.answer", "Route"),
    ("vane_agent.domain.answer", "UsageTotals"),
    ("vane_agent.domain.results", "QueryResult"),
]


def open_checkpointer(path: Path) -> SqliteSaver:
    """Open, creating if needed, the checkpoint database at ``path``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, check_same_thread=False)
    saver = SqliteSaver(connection, serde=JsonPlusSerializer(allowed_msgpack_modules=_STATE_TYPES))
    saver.setup()
    return saver
