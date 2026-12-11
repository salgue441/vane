"""Bronze events for what a replayed OpenF1 recording adds, from the synthetic fixture.

The replayer downloads the synthetic recording and replays it; the consumer's
telemetry decoder and the contracts read what it published.
"""

import json
from pathlib import Path

from vane_config.domain.store import SettingsStore
from vane_config.testing import StubSource
from vane_consumer.domain.envelope import CdcEvent
from vane_consumer.domain.telemetry import decode_telemetry
from vane_contracts.catalog import default_registry
from vane_replayer.adapters.csv_dump import CsvDumpReader
from vane_replayer.adapters.openf1_cache import FileRecordingCache
from vane_replayer.app.catalog import Catalog
from vane_replayer.app.fetch_telemetry import fetch_telemetry
from vane_replayer.app.live import LiveReplay
from vane_replayer.app.recordings import load_recordings
from vane_replayer.domain.settings import ReplayerSettings
from vane_replayer.domain.tables import Table
from vane_replayer.testing import (
    FakePublisher,
    FakeStore,
    MemoryProgress,
    RecordingSleeper,
    StepClock,
    SyntheticOpenF1,
)
from warehouse.tests_py.bronze import Event, row_values
from warehouse.tests_py.paths import FIXTURE_DIR

_TABLES = (Table.STINTS, Table.RACE_CONTROL_MESSAGES, Table.WEATHER_SAMPLES)
_FIRST_LSN = 1_000_000


def openf1_events(workdir: Path) -> list[Event]:
    """Return the change events and telemetry of the synthetic recording."""
    cache = FileRecordingCache(workdir)
    catalog = Catalog(CsvDumpReader(FIXTURE_DIR))
    fetch_telemetry(SyntheticOpenF1(), cache, catalog, season=2024, rounds=(5,))
    store, publisher = FakeStore(), FakePublisher()
    LiveReplay(
        reader=CsvDumpReader(FIXTURE_DIR),
        store=store,
        progress=MemoryProgress(),
        settings=SettingsStore(ReplayerSettings, StubSource({"live_season": 2024})),
        sleeper=RecordingSleeper(),
        clock=StepClock(),
        recordings=load_recordings(cache),
        publisher=publisher,
    ).run()
    events = [
        Event(table.value, "c", row_values(row), _FIRST_LSN + n)
        for table in _TABLES
        for n, row in enumerate(store.table(table))
    ]
    registry = default_registry()
    for offset, sample in enumerate(publisher.sent):
        decoded = decode_telemetry(sample.topic, json.dumps(sample.value).encode(), offset)
        assert isinstance(decoded, CdcEvent)
        record = registry.model(decoded.stream).model_validate_json(json.dumps(sample.value))
        events.append(Event(decoded.stream, "c", record.model_dump(), offset))
    return events
