from pathlib import Path
from typing import Any

from vane_config.domain.store import SettingsStore
from vane_config.testing import StubSource
from vane_replayer.adapters.csv_dump import CsvDumpReader
from vane_replayer.app.live import LiveReplay, LiveReport
from vane_replayer.domain.chaos import Fault
from vane_replayer.domain.settings import ReplayerSettings
from vane_replayer.domain.tables import Table
from vane_replayer.testing import (
    FakeStore,
    MemoryProgress,
    RecordingSleeper,
    ReplayInterrupted,
    StepClock,
)

FIXTURE = Path(__file__).parents[1] / "fixtures" / "weekend"
ROW_FAULTS: dict[str, Any] = {
    "seed": 5,
    "non_positive_lap_time_rate": 0.1,
    "null_reference_rate": 0.2,
    "unknown_status_rate": 0.2,
    "lap_number_rate": 0.1,
}
ALWAYS_DRIFTING: dict[str, Any] = {"schema_drift": {"rate": 1, "table": "pit_stops"}}


def replay(
    store: FakeStore,
    progress: MemoryProgress,
    chaos: dict[str, Any],
    sleeper: RecordingSleeper | None = None,
) -> LiveReport:
    settings = SettingsStore(ReplayerSettings, StubSource({"live_season": 2024, "chaos": chaos}))
    return LiveReplay(
        reader=CsvDumpReader(FIXTURE),
        store=store,
        progress=progress,
        settings=settings,
        sleeper=sleeper or RecordingSleeper(),
        clock=StepClock(),
    ).run()


def clean_run() -> FakeStore:
    store = FakeStore()
    replay(store, MemoryProgress(), {})
    return store


def real_rows(store: FakeStore) -> dict[Any, Any]:
    return {key: row for key, row in store.rows.items() if not row.source_ref.startswith("chaos:")}


def test_a_replay_without_chaos_writes_no_ghosts_and_changes_no_schema() -> None:
    store = clean_run()

    assert real_rows(store) == store.rows
    assert store.drift_history == [None]


def test_row_faults_add_ghosts_and_leave_the_real_data_as_it_was() -> None:
    store = FakeStore()

    report = replay(store, MemoryProgress(), ROW_FAULTS)

    assert real_rows(store) == clean_run().rows
    assert set(report.faults) == set(Fault)
    assert sum(report.faults.values()) == len(store.rows) - len(real_rows(store))


def test_a_ghost_is_written_after_the_row_it_shadows() -> None:
    store = FakeStore()
    replay(store, MemoryProgress(), {"lap_number_rate": 1})

    laps = [row_id for kind, table, row_id in store.log if table is Table.LAPS]
    first, second = (store.rows[(Table.LAPS, row_id)] for row_id in laps[:2])
    assert second.source_ref == f"chaos:lap_number:{first.source_ref}"


def test_an_interrupted_replay_resumes_with_the_same_faults_and_no_duplicates() -> None:
    uninterrupted = FakeStore()
    replay(uninterrupted, MemoryProgress(), ROW_FAULTS)
    store, progress = FakeStore(), MemoryProgress()
    try:
        replay(store, progress, ROW_FAULTS, RecordingSleeper(crash_after=200))
    except ReplayInterrupted:
        pass
    else:
        raise AssertionError("the replay was meant to be interrupted")

    replay(store, progress, ROW_FAULTS)

    assert store.rows == uninterrupted.rows


def test_replaying_again_after_the_end_writes_nothing_new() -> None:
    store, progress = FakeStore(), MemoryProgress()
    replay(store, progress, ROW_FAULTS)
    rows = dict(store.rows)

    report = replay(store, progress, ROW_FAULTS)

    assert store.rows == rows
    assert not report.faults


def test_a_drift_adds_the_column_and_the_end_of_the_replay_drops_it() -> None:
    store = FakeStore()

    replay(store, MemoryProgress(), ALWAYS_DRIFTING)

    assert store.drift_history == [Table.PIT_STOPS, None]


def test_a_short_drift_is_added_and_dropped_while_the_replay_runs() -> None:
    store = FakeStore()
    chaos = {"seed": 1, "schema_drift": {"rate": 0.005, "table": "laps", "duration_events": 20}}

    replay(store, MemoryProgress(), chaos)

    assert store.drift_history.count(Table.LAPS) > 1
    assert store.drift_history[-1] is None
