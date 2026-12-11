"""Operational store over Postgres.

All SQL is parameterised. Table and column identifiers come only from the
fixed allow-list in ``vane_replayer.domain.tables`` and are composed with
``psycopg.sql.Identifier``; no identifier is ever taken from data.

Writes are idempotent upserts by id. Two guards keep a restart from undoing
progress: a session's status only moves forward, and an entry that is final is
never overwritten by a non-final one. A row whose values are unchanged is left
alone, so replaying produces no spurious change events.
"""

from collections.abc import Mapping, Sequence
from contextlib import AbstractContextManager
from typing import Literal
from uuid import UUID

import psycopg
from psycopg import sql

from vane_replayer.domain.chaos import DRIFT_COLUMN
from vane_replayer.domain.events import Scalar
from vane_replayer.domain.rows import Row
from vane_replayer.domain.tables import TABLE_COLUMNS, Table, updatable_columns

SCHEMA = "f1"
_COPY_THRESHOLD = 100
_IMMUTABLE_COLUMNS = frozenset({"id", "source_ref"})


def _rank(status: sql.Composable) -> sql.Composed:
    return sql.SQL("case {} when 'scheduled' then 0 when 'live' then 1 else 2 end").format(status)


_SESSION_GUARD = sql.SQL("{} >= {}").format(
    _rank(sql.SQL("excluded.status")), _rank(sql.SQL("t.status"))
)
_ENTRY_GUARD = sql.SQL("not (t.is_final and not excluded.is_final)")
_GUARDS: Mapping[Table, sql.Composable] = {
    Table.SESSIONS: _SESSION_GUARD,
    Table.SESSION_ENTRIES: _ENTRY_GUARD,
}


def _identifiers(names: Sequence[str]) -> sql.Composed:
    return sql.SQL(", ").join(sql.Identifier(name) for name in names)


def _upsert_statement(table: Table, source: sql.Composable) -> sql.Composed:
    """Build ``insert ... on conflict (id) do update`` reading rows from ``source``."""
    columns = TABLE_COLUMNS[table]
    updatable = updatable_columns(table)
    assignments = sql.SQL(", ").join(
        sql.SQL("{} = excluded.{}").format(sql.Identifier(c), sql.Identifier(c)) for c in updatable
    )
    current = sql.SQL(", ").join(sql.SQL("t.{}").format(sql.Identifier(c)) for c in updatable)
    incoming = sql.SQL(", ").join(
        sql.SQL("excluded.{}").format(sql.Identifier(c)) for c in updatable
    )
    conditions: list[sql.Composable] = [
        sql.SQL("({}) is distinct from ({})").format(current, incoming)
    ]
    if table in _GUARDS:
        conditions.append(_GUARDS[table])
    return sql.SQL(
        "insert into {schema}.{table} as t ({columns}) {source} "
        "on conflict (id) do update set {assignments} where {conditions}"
    ).format(
        schema=sql.Identifier(SCHEMA),
        table=sql.Identifier(table.value),
        columns=_identifiers(columns),
        source=source,
        assignments=assignments,
        conditions=sql.SQL(" and ").join(conditions),
    )


def _values(table: Table, row: Row) -> tuple[object, ...]:
    return tuple(getattr(row, column) for column in TABLE_COLUMNS[table])


class PostgresStore:
    """Writes operational rows to the ``f1`` schema of a Postgres database."""

    def __init__(self, connection: psycopg.Connection) -> None:
        """Use ``connection``, which should be in autocommit mode."""
        self._connection = connection

    def transaction(self) -> AbstractContextManager[object]:
        """Commit the writes of the block, and of anything else on this connection, together."""
        return self._connection.transaction()

    def upsert(self, table: Table, rows: Sequence[Row]) -> None:
        """Insert rows, or overwrite those whose id already exists.

        Small batches use ``executemany``; large ones are copied into a
        staging table and merged in one statement.
        """
        if not rows:
            return
        with self._connection.transaction():
            if len(rows) < _COPY_THRESHOLD:
                self._insert_many(table, rows)
            else:
                self._copy_merge(table, rows)

    def _insert_many(self, table: Table, rows: Sequence[Row]) -> None:
        placeholders = sql.SQL(", ").join(sql.Placeholder() for _ in TABLE_COLUMNS[table])
        statement = _upsert_statement(table, sql.SQL("values ({})").format(placeholders))
        with self._connection.cursor() as cursor:
            cursor.executemany(statement, [_values(table, row) for row in rows])

    def _copy_merge(self, table: Table, rows: Sequence[Row]) -> None:
        stage = sql.Identifier(f"stage_{table.value}")
        columns = _identifiers(TABLE_COLUMNS[table])
        with self._connection.cursor() as cursor:
            cursor.execute(
                sql.SQL(
                    "create temp table {} on commit drop as select {} from {}.{} with no data"
                ).format(stage, columns, sql.Identifier(SCHEMA), sql.Identifier(table.value))
            )
            copy = sql.SQL("copy {} ({}) from stdin").format(stage, columns)
            with cursor.copy(copy) as writer:
                for row in rows:
                    writer.write_row(_values(table, row))
            source = sql.SQL("select {} from {}").format(columns, stage)
            cursor.execute(_upsert_statement(table, source))

    def set_drift(self, target: Table | None) -> None:
        """Give ``target`` the schema-drift column and take it from every other table."""
        with self._connection.transaction(), self._connection.cursor() as cursor:
            drifted = self._drifted_tables(cursor)
            for table in drifted:
                if table is not target:
                    self._alter(cursor, table, "drop column")
            if target is not None and target not in drifted:
                self._alter(cursor, target, "add column")

    @staticmethod
    def _drifted_tables(cursor: psycopg.Cursor) -> set[Table]:
        cursor.execute(
            "select table_name from information_schema.columns "
            "where table_schema = %s and column_name = %s",
            (SCHEMA, DRIFT_COLUMN),
        )
        return {Table(row[0]) for row in cursor.fetchall()}

    @staticmethod
    def _alter(
        cursor: psycopg.Cursor, table: Table, action: Literal["add column", "drop column"]
    ) -> None:
        column = sql.Identifier(DRIFT_COLUMN)
        clause = (
            sql.SQL("add column {} text").format(column)
            if action == "add column"
            else sql.SQL("drop column {}").format(column)
        )
        statement = sql.SQL("alter table {}.{} {}").format(
            sql.Identifier(SCHEMA), sql.Identifier(table.value), clause
        )
        cursor.execute(statement)

    def update(self, table: Table, row_id: UUID, changes: Mapping[str, Scalar]) -> None:
        """Change columns of an existing row.

        A session's status is only changed if the new one is not behind the
        current one.

        Raises:
            ValueError: a column is not one the table allows changing.
            LookupError: the row does not exist.

        """
        allowed = set(updatable_columns(table)) - _IMMUTABLE_COLUMNS
        unknown = sorted(set(changes) - allowed)
        if unknown:
            raise ValueError(f"column {unknown[0]!r} cannot be updated on {table.value}")
        with self._connection.transaction(), self._connection.cursor() as cursor:
            cursor.execute(*self._update_statement(table, row_id, changes))
            if cursor.rowcount == 0 and not self._exists(cursor, table, row_id):
                raise LookupError(f"no row {row_id} in {table.value}")

    @staticmethod
    def _update_statement(
        table: Table, row_id: UUID, changes: Mapping[str, Scalar]
    ) -> tuple[sql.Composed, list[Scalar | UUID]]:
        assignments = sql.SQL(", ").join(
            sql.SQL("{} = %s").format(sql.Identifier(column)) for column in changes
        )
        conditions: list[sql.Composable] = [sql.SQL("id = %s")]
        params: list[Scalar | UUID] = [*changes.values(), row_id]
        if table is Table.SESSIONS and "status" in changes:
            conditions.append(
                sql.SQL("{} >= {}").format(
                    _rank(sql.Placeholder()), _rank(sql.Identifier("status"))
                )
            )
            params.append(changes["status"])
        statement = sql.SQL("update {}.{} as t set {} where {}").format(
            sql.Identifier(SCHEMA),
            sql.Identifier(table.value),
            assignments,
            sql.SQL(" and ").join(conditions),
        )
        return statement, params

    @staticmethod
    def _exists(cursor: psycopg.Cursor, table: Table, row_id: UUID) -> bool:
        query = sql.SQL("select 1 from {}.{} where id = %s").format(
            sql.Identifier(SCHEMA), sql.Identifier(table.value)
        )
        return cursor.execute(query, (row_id,)).fetchone() is not None
