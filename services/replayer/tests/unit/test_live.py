from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from uuid import UUID

import pytest

from vane_config.domain.store import SettingsStore
from vane_config.testing import StubSource
from vane_replayer.adapters.csv_dump import CsvDumpReader
from vane_replayer.app.backfill import Backfill
from vane_replayer.app.live import LiveReplay
from vane_replayer.domain.progress import Progress
from vane_replayer.domain.rows import SessionEntryRow, SessionRow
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
BIG_IDLE = 1e9


class Harness:
    def __init__(self, **settings: float) -> None:
        self.source = StubSource({"live_season": 2024, **settings})
        self.settings = SettingsStore(ReplayerSettings, self.source)
        self.store = FakeStore()
        self.progress = MemoryProgress()

    def replay(
        self, sleeper: RecordingSleeper | None = None, beat: Callable[[], None] = lambda: None
    ) -> RecordingSleeper:
        sleeper = sleeper or RecordingSleeper()
        LiveReplay(
            reader=CsvDumpReader(FIXTURE),
            store=self.store,
            progress=self.progress,
            settings=self.settings,
            sleeper=sleeper,
            clock=StepClock(),
            beat=beat,
        ).run()
        return sleeper


REFERENCE = {Table.CIRCUITS, Table.DRIVERS, Table.TEAMS}


def replayed_writes(store: FakeStore) -> list[tuple[str, Table, UUID]]:
    """Writes of the season itself; reference data is re-upserted on every start."""
    return [entry for entry in store.log if entry[1] not in REFERENCE]


def test_replay_ends_in_the_same_state_as_a_backfill() -> None:
    harness = Harness()
    harness.replay()
    backfilled = FakeStore()
    settings = SettingsStore(ReplayerSettings, StubSource({"live_season": 2025}))
    Backfill(CsvDumpReader(FIXTURE), backfilled, settings, StepClock()).run()

    assert harness.store.rows == backfilled.rows


def test_every_session_goes_scheduled_then_live_then_finished_in_order() -> None:
    harness = Harness()
    harness.replay()

    histories = harness.store.session_statuses
    assert len(histories) == 9
    assert all(h == ["scheduled", "live", "finished"] for h in histories.values())


def test_entries_are_inserted_unclassified_and_end_final() -> None:
    harness = Harness()
    harness.replay()

    entries = [
        r for r in harness.store.table(Table.SESSION_ENTRIES) if isinstance(r, SessionEntryRow)
    ]
    assert len(entries) == 130
    assert all(entry.is_final for entry in entries)
    first_writes = [e for e in harness.store.log if e[1] is Table.SESSION_ENTRIES]
    assert first_writes[0][0] == "upsert"
    assert harness.store.writes("upsert", Table.SESSION_ENTRIES) == 130
    assert harness.store.writes("update", Table.SESSION_ENTRIES) == 260


def test_sessions_replay_in_start_order() -> None:
    harness = Harness()
    harness.replay()

    live_order = [
        entry[2]
        for entry in harness.store.log
        if entry[0] == "update" and entry[1] is Table.SESSIONS
    ]
    sessions = {r.id: r for r in harness.store.table(Table.SESSIONS) if isinstance(r, SessionRow)}
    starts = [sessions[session_id].starts_at for session_id in dict.fromkeys(live_order)]
    assert starts == sorted(starts, key=lambda s: (s is None, s))


def test_no_wait_before_the_first_event_and_none_exceeds_the_idle_cap() -> None:
    harness = Harness(max_idle_seconds=2.0)

    sleeper = harness.replay()

    assert sleeper.waits
    assert max(sleeper.waits) <= 2.0
    assert all(wait > 0 for wait in sleeper.waits)


def reload_after(harness: Harness, calls: int, new: dict[str, float]) -> RecordingSleeper:
    class ReloadingSleeper(RecordingSleeper):
        def sleep(self, seconds: float) -> None:
            super().sleep(seconds)
            if len(self.waits) == calls:
                harness.source.replace({"live_season": 2024, **new})
                harness.settings.reload()

    return ReloadingSleeper()


def test_speed_reload_changes_pacing_from_the_next_batch() -> None:
    baseline = Harness(max_idle_seconds=BIG_IDLE, speed=600.0).replay().waits
    harness = Harness(max_idle_seconds=BIG_IDLE, speed=600.0)

    waits = harness.replay(
        reload_after(harness, 50, {"max_idle_seconds": BIG_IDLE, "speed": 1200.0})
    ).waits

    assert len(waits) == len(baseline)
    assert waits[:50] == baseline[:50]
    assert waits[50:] == pytest.approx([wait / 2 for wait in baseline[50:]])


def test_idle_cap_reload_changes_pacing_from_the_next_batch() -> None:
    harness = Harness(max_idle_seconds=BIG_IDLE, speed=600.0)

    waits = harness.replay(
        reload_after(harness, 20, {"max_idle_seconds": 0.0, "speed": 600.0})
    ).waits

    assert len(waits) == 20
    assert all(wait > 0 for wait in waits)


def crash_then_resume(crash_after: int) -> Harness:
    harness = Harness()
    with pytest.raises(ReplayInterrupted):
        harness.replay(RecordingSleeper(crash_after=crash_after))
    harness.replay()
    return harness


@pytest.mark.parametrize("crash_after", [1, 10, 400, 1500])
def test_restart_mid_season_resumes_without_duplicating_writes(crash_after: int) -> None:
    uninterrupted = Harness()
    uninterrupted.replay()

    resumed = crash_then_resume(crash_after)

    assert resumed.store.rows == uninterrupted.store.rows
    assert replayed_writes(resumed.store) == replayed_writes(uninterrupted.store)
    assert resumed.store.session_statuses == uninterrupted.store.session_statuses


def test_restarting_a_finished_replay_writes_nothing() -> None:
    harness = Harness()
    harness.replay()
    writes = replayed_writes(harness.store)

    harness.replay()

    assert replayed_writes(harness.store) == writes


def test_progress_records_the_last_session_as_complete() -> None:
    harness = Harness()
    harness.replay()

    assert harness.progress.position is not None
    assert harness.progress.position.complete


def test_progress_naming_an_unknown_session_is_an_error() -> None:
    harness = Harness()
    harness.progress.save(Progress("session_gone", 3, complete=False))

    with pytest.raises(LookupError, match="session_gone"):
        harness.replay()


def test_a_season_with_no_data_replays_nothing() -> None:
    harness = Harness(live_season=2030)

    harness.replay()

    assert harness.store.table(Table.SESSIONS) == []
    assert harness.store.table(Table.DRIVERS) != []


class TransactionalStore(FakeStore):
    def __init__(self) -> None:
        super().__init__()
        self.depth = 0
        self.transactions = 0

    @contextmanager
    def transaction(self) -> Iterator[None]:
        self.depth += 1
        self.transactions += 1
        try:
            yield
        finally:
            self.depth -= 1


class CheckingProgress(MemoryProgress):
    def __init__(self, store: TransactionalStore) -> None:
        super().__init__()
        self.store = store
        self.saved_outside_transaction = 0

    def save(self, progress: Progress) -> None:
        if self.store.depth == 0:
            self.saved_outside_transaction += 1
        super().save(progress)


def test_each_batch_and_its_progress_are_written_in_one_transaction() -> None:
    store = TransactionalStore()
    progress = CheckingProgress(store)

    LiveReplay(
        reader=CsvDumpReader(FIXTURE),
        store=store,
        progress=progress,
        settings=SettingsStore(ReplayerSettings, StubSource({"live_season": 2024})),
        sleeper=RecordingSleeper(),
        clock=StepClock(),
    ).run()

    assert store.transactions > 1000
    assert progress.saved_outside_transaction == 0


def test_the_replay_beats_for_every_event_batch() -> None:
    beats: list[None] = []
    sleeper = Harness().replay(beat=lambda: beats.append(None))

    assert len(beats) >= len(sleeper.waits) > 0
