"""Replay progress kept in Postgres, outside the replicated ``f1`` schema."""

import psycopg

from vane_replayer.domain.progress import Progress

_CREATE = """
create schema if not exists f1_meta;
create table if not exists f1_meta.replay_progress (
    name text primary key,
    session_ref text not null,
    events_done integer not null,
    complete boolean not null,
    updated_at timestamptz not null default now()
)
"""
_NAME = "live"


class PostgresProgressStore:
    """Stores the live replay position in ``f1_meta.replay_progress``.

    The schema is separate from ``f1`` so the CDC publication, which covers
    ``f1`` only, never sees these writes.
    """

    def __init__(self, connection: psycopg.Connection) -> None:
        """Create the table if needed; ``connection`` should be in autocommit mode."""
        self._connection = connection
        connection.execute(_CREATE)

    def load(self) -> Progress | None:
        """Return the saved position, or ``None`` if none was saved."""
        row = self._connection.execute(
            "select session_ref, events_done, complete from f1_meta.replay_progress "
            "where name = %s",
            (_NAME,),
        ).fetchone()
        return None if row is None else Progress(row[0], row[1], complete=row[2])

    def save(self, progress: Progress) -> None:
        """Replace the saved position."""
        self._connection.execute(
            "insert into f1_meta.replay_progress (name, session_ref, events_done, complete) "
            "values (%s, %s, %s, %s) on conflict (name) do update set "
            "session_ref = excluded.session_ref, events_done = excluded.events_done, "
            "complete = excluded.complete, updated_at = now()",
            (_NAME, progress.session_ref, progress.events_done, progress.complete),
        )
