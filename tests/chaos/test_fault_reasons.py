"""Every fault the replayer can inject is quarantined under its own reason.

The fixture weekend is replayed with one fault at a time, and what it writes is
put on the wire the way the change data capture would and fed to the consumer.
"""

from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Any
from uuid import UUID

import pytest
from warehouse.tests_py.bronze import row_values
from warehouse.tests_py.paths import FIXTURE_DIR

from vane_config.domain.store import SettingsStore
from vane_config.testing import StubSource
from vane_consumer.app.ingest import IngestDeps, IngestService
from vane_consumer.domain.normaliser import Normaliser
from vane_consumer.domain.settings import ConsumerSettings
from vane_consumer.testing import (
    FakeBronzeSink,
    FakeClock,
    FakeDeadLetterSink,
    FakeSource,
    envelope,
    message,
)
from vane_contracts.catalog import default_registry
from vane_replayer.adapters.csv_dump import CsvDumpReader
from vane_replayer.app.live import LiveReplay
from vane_replayer.domain.chaos import DRIFT_COLUMN
from vane_replayer.domain.rows import Row
from vane_replayer.domain.settings import ReplayerSettings
from vane_replayer.domain.tables import Table
from vane_replayer.testing import FakeStore, MemoryProgress, RecordingSleeper, StepClock

_EPOCH = date(1970, 1, 1)


class WireStore(FakeStore):
    """Keeps every inserted row as the message change data capture would send."""

    def __init__(self) -> None:
        super().__init__()
        self.wire: list[tuple[Table, dict[str, Any]]] = []
        self.drifted: Table | None = None

    def set_drift(self, target: Table | None) -> None:
        super().set_drift(target)
        self.drifted = target

    def upsert(self, table: Table, rows: Sequence[Row]) -> None:
        super().upsert(table, rows)
        for row in rows:
            image = {name: _wire(value) for name, value in row_values(row).items()}
            if table is self.drifted:
                image[DRIFT_COLUMN] = None
            self.wire.append((table, image))


def _wire(value: object) -> object:
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return (value - _EPOCH).days
    if isinstance(value, Decimal | UUID):
        return str(value)
    return value


def quarantined(chaos: dict[str, Any]) -> list[tuple[str, str]]:
    """Replay with ``chaos`` and return ``(stream, reason)`` of every dead letter."""
    store = WireStore()
    settings = SettingsStore(ReplayerSettings, StubSource({"live_season": 2024, "chaos": chaos}))
    LiveReplay(
        reader=CsvDumpReader(FIXTURE_DIR),
        store=store,
        progress=MemoryProgress(),
        settings=settings,
        sleeper=RecordingSleeper(),
        clock=StepClock(),
    ).run()
    messages = [
        message(offset, envelope("c", image, lsn=offset), topic=f"vane.f1.{table.value}")
        for offset, (table, image) in enumerate(store.wire)
    ]
    source = FakeSource(messages, poll_size=1000)
    dead = FakeDeadLetterSink()
    registry = default_registry()
    deps = IngestDeps(
        source, FakeBronzeSink(), dead, FakeClock(), registry, Normaliser.from_registry(registry)
    )
    service = IngestService(deps, SettingsStore(ConsumerSettings, StubSource({"max_rows": 500})))
    while not source.drained:
        service.run_once()
    service.shutdown()
    return [(r.stream, r.reason) for batch in dead.delivered for r in batch.records]


def test_a_replay_without_chaos_quarantines_nothing() -> None:
    assert quarantined({}) == []


@pytest.mark.parametrize(
    ("chaos", "stream", "reasons"),
    [
        ({"non_positive_lap_time_rate": 0.05}, "laps", {"non_positive_duration"}),
        ({"null_reference_rate": 0.3}, "session_entries", {"null_reference"}),
        ({"unknown_status_rate": 0.3}, "session_entries", {"unknown_value"}),
        (
            {"lap_number_rate": 0.05},
            "laps",
            {"duplicate_lap_number", "out_of_order_lap_number"},
        ),
        ({"schema_drift": {"rate": 1, "table": "pit_stops"}}, "pit_stops", {"unknown_field"}),
    ],
    ids=["lap_time", "null_reference", "status", "lap_number", "schema_drift"],
)
def test_each_fault_has_its_own_reason_and_only_its_own_stream(
    chaos: dict[str, Any], stream: str, reasons: set[str]
) -> None:
    found = quarantined(chaos)

    assert {reason for _, reason in found} == reasons
    assert {name for name, _ in found} == {stream}
