from collections import Counter
from decimal import Decimal
from pathlib import Path

from vane_config.domain.store import SettingsStore
from vane_config.testing import StubSource
from vane_replayer.adapters.csv_dump import CsvDumpReader
from vane_replayer.app.backfill import Backfill, BackfillReport
from vane_replayer.domain.rows import (
    DriverStandingRow,
    LapRow,
    SessionEntryRow,
    SessionRow,
    SessionStatus,
)
from vane_replayer.domain.settings import ReplayerSettings
from vane_replayer.domain.tables import Table
from vane_replayer.testing import FakeStore, StepClock

FIXTURE = Path(__file__).parents[1] / "fixtures" / "weekend"


def run_backfill(
    live_season: int, store: FakeStore | None = None, batch_size: int = 1000
) -> tuple[FakeStore, BackfillReport]:
    store = store or FakeStore()
    settings = SettingsStore(
        ReplayerSettings, StubSource({"live_season": live_season, "batch_size": batch_size})
    )
    report = Backfill(CsvDumpReader(FIXTURE), store, settings, StepClock()).run()
    return store, report


def test_loads_reference_data_and_every_earlier_season() -> None:
    store, report = run_backfill(live_season=2025)

    assert len(store.table(Table.CIRCUITS)) == 1
    assert len(store.table(Table.DRIVERS)) == 21
    assert len(store.table(Table.TEAMS)) == 10
    assert len(store.table(Table.SEASONS)) == 1
    assert len(store.table(Table.ROUNDS)) == 1
    assert len(store.table(Table.SESSIONS)) == 9
    assert len(store.table(Table.SESSION_ENTRIES)) == 130
    assert len(store.table(Table.LAPS)) == 1886
    assert len(store.table(Table.PIT_STOPS)) == 41
    assert report.rows[Table.LAPS] == 1886
    assert report.elapsed_seconds > 0


def test_live_season_is_not_backfilled_but_reference_data_is() -> None:
    store, _ = run_backfill(live_season=2024)

    assert len(store.table(Table.DRIVERS)) == 21
    for table in (Table.SEASONS, Table.ROUNDS, Table.SESSIONS, Table.SESSION_ENTRIES, Table.LAPS):
        assert store.table(table) == []


def test_backfilled_sessions_are_finished_and_entries_final() -> None:
    store, _ = run_backfill(live_season=2025)

    sessions = [row for row in store.table(Table.SESSIONS) if isinstance(row, SessionRow)]
    assert {row.status for row in sessions} == {SessionStatus.FINISHED}
    entries = [
        row for row in store.table(Table.SESSION_ENTRIES) if isinstance(row, SessionEntryRow)
    ]
    assert all(row.is_final for row in entries)
    assert any(row.points == Decimal(25) for row in entries)


def test_laps_are_unique_per_entry_and_none_is_dropped() -> None:
    store, _ = run_backfill(live_season=2025)

    laps = [row for row in store.table(Table.LAPS) if isinstance(row, LapRow)]
    counts = Counter((lap.session_entry_id, lap.lap_number) for lap in laps)
    assert max(counts.values()) == 1


def test_only_race_standings_are_loaded() -> None:
    store, _ = run_backfill(live_season=2025)

    drivers = [
        r for r in store.table(Table.REFERENCE_DRIVER_STANDINGS) if isinstance(r, DriverStandingRow)
    ]
    teams = store.table(Table.REFERENCE_TEAM_STANDINGS)
    assert len(drivers) == 21
    assert len(teams) == 10
    assert {row.source_ref.split(":")[0] for row in drivers} == {"driverchampionship"}
    assert len({row.round_id for row in drivers}) == 1


def test_rerunning_changes_nothing() -> None:
    store, _ = run_backfill(live_season=2025)
    before = dict(store.rows)

    run_backfill(live_season=2025, store=store)

    assert store.rows == before


def test_writes_are_chunked_by_batch_size() -> None:
    store, _ = run_backfill(live_season=2025, batch_size=7)

    assert max(store.batch_sizes) == 7
    assert len(store.table(Table.LAPS)) == 1886


def test_the_backfill_beats_for_every_chunk_written() -> None:
    beats: list[None] = []
    settings = SettingsStore(ReplayerSettings, StubSource({"live_season": 2025}))

    report = Backfill(
        CsvDumpReader(FIXTURE), FakeStore(), settings, StepClock(), beat=lambda: beats.append(None)
    ).run()

    assert len(beats) >= len(report.rows)
