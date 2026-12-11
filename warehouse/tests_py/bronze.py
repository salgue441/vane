"""Turns a Jolpica dump directory into local Bronze Parquet files.

The replayer's own domain mapping produces the operational rows (through its
backfill, into an in-memory store); the consumer's own Parquet encoder and key
layout write them. Nothing about either is re-implemented here.
"""

from collections import defaultdict
from collections.abc import Mapping, Sequence
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass, fields
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from enum import Enum
from itertools import batched
from pathlib import Path
from typing import Any
from uuid import UUID

from vane_config.domain.store import SettingsStore
from vane_config.testing import StubSource
from vane_consumer.adapters.parquet import ParquetEncoder
from vane_consumer.adapters.s3_sink import bronze_key
from vane_consumer.domain.bronze import BronzeBatch, BronzeRow
from vane_consumer.domain.envelope import Op
from vane_contracts.catalog import default_registry
from vane_replayer.adapters.csv_dump import CsvDumpReader
from vane_replayer.app.backfill import Backfill
from vane_replayer.domain.events import Scalar
from vane_replayer.domain.rows import Row
from vane_replayer.domain.settings import ReplayerSettings
from vane_replayer.domain.tables import Table
from vane_replayer.testing import StepClock

BASE_TIME = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
ROW_TIMESTAMP = datetime(2026, 1, 1, tzinfo=UTC)
ALL_SEASONS = 9999


@dataclass(frozen=True, slots=True)
class Event:
    """One change event to land in Bronze.

    Attributes:
        table: Operational table (contract stream) name.
        op: ``c``, ``u``, ``d`` or ``r``.
        values: Contract field values; for a delete, the before image.
        lsn: Log sequence number.
        ingested_at: When the consumer accepted the event.

    """

    table: str
    op: str
    values: Mapping[str, Any]
    lsn: int
    ingested_at: datetime = BASE_TIME


class CollectingStore:
    """An operational store that keeps upserted rows in memory."""

    def __init__(self) -> None:
        """Start empty."""
        self.rows: dict[Table, list[Row]] = defaultdict(list)

    def upsert(self, table: Table, rows: Sequence[Row]) -> None:
        """Remember the rows."""
        self.rows[table].extend(rows)

    def update(self, table: Table, row_id: UUID, changes: Mapping[str, Scalar]) -> None:
        """Refuse updates; a backfill never issues them."""
        raise NotImplementedError

    def set_drift(self, target: Table | None) -> None:
        """Refuse schema changes; a backfill never issues them."""
        raise NotImplementedError

    def transaction(self) -> AbstractContextManager[object]:
        """Return a context manager that does nothing."""
        return nullcontext()


def row_values(row: Row) -> dict[str, Any]:
    """Return a mapped row as contract field values, enums as their string value."""
    values: dict[str, Any] = {}
    for field in fields(row):
        value = getattr(row, field.name)
        values[field.name] = stored_value(value)
    values["created_at"] = ROW_TIMESTAMP
    values["updated_at"] = ROW_TIMESTAMP
    return values


def stored_value(value: object) -> object:
    """Return a value as Postgres would store and Debezium would emit it.

    Enums become their string value; decimals are rounded half away from zero
    to the two places of ``numeric(_, 2)``, because the source dump carries
    float noise such as ``1.1400000000000001``.
    """
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, Decimal):
        return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return value


def build_events(dump_dir: Path) -> list[Event]:
    """Map every table of a dump to insert events, in final state.

    The replayer's backfill does the mapping; LSNs increase across tables in
    the replayer's dependency order.
    """
    store = CollectingStore()
    settings = SettingsStore(ReplayerSettings, StubSource({"live_season": ALL_SEASONS}))
    Backfill(CsvDumpReader(dump_dir), store, settings, StepClock()).run()
    events: list[Event] = []
    lsn = 0
    for table in Table:
        for row in store.rows[table]:
            lsn += 1
            events.append(Event(table.value, "c", row_values(row), lsn))
    return events


def write_bronze(
    root: Path, events: Sequence[Event], *, rows_per_file: int = 100_000, first_offset: int = 0
) -> list[Path]:
    """Write events as Bronze Parquet files under ``root`` and return their paths.

    One file per table and chunk, named by the consumer's own key function.
    ``first_offset`` keeps file names unique across several calls.
    """
    encoder = ParquetEncoder.from_registry(default_registry())
    by_table: dict[str, list[Event]] = defaultdict(list)
    for event in events:
        by_table[event.table].append(event)
    written: list[Path] = []
    for table, table_events in by_table.items():
        offset = first_offset
        for chunk in batched(table_events, rows_per_file, strict=False):
            rows = tuple(_bronze_row(offset + i, e) for i, e in enumerate(chunk))
            offset += len(chunk)
            batch = BronzeBatch(table, f"vane.f1.{table}", 0, chunk[0].ingested_at, rows)
            path = root / bronze_key(batch)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(encoder.encode(batch))
            written.append(path)
    return written


def _bronze_row(offset: int, event: Event) -> BronzeRow:
    return BronzeRow(
        offset=offset,
        op=Op(event.op),
        lsn=event.lsn,
        source_ts_ms=int(event.ingested_at.timestamp() * 1000),
        contract_version=1,
        ingested_at=event.ingested_at,
        values=event.values,
    )
