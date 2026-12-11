import csv
import shutil
from pathlib import Path

import pytest

from vane_config.domain.store import SettingsStore
from vane_config.testing import StubSource
from vane_replayer.adapters.csv_dump import CsvDumpReader
from vane_replayer.app.backfill import Backfill
from vane_replayer.app.live import LiveReplay
from vane_replayer.domain.rows import SessionRow, SessionStatus
from vane_replayer.domain.settings import ReplayerSettings
from vane_replayer.domain.tables import Table
from vane_replayer.testing import FakeStore, MemoryProgress, RecordingSleeper, StepClock

FIXTURE = Path(__file__).parents[1] / "fixtures" / "weekend"


@pytest.fixture
def dump_with_cancelled_session(tmp_path: Path) -> Path:
    directory = tmp_path / "dump"
    shutil.copytree(FIXTURE, directory)
    path = directory / "formula_one_session.csv"
    with path.open(newline="", encoding="utf-8") as source:
        rows = list(csv.DictReader(source))
    cancelled = {**rows[0], "id": "999999", "api_id": "session_cancelled", "is_cancelled": "t"}
    cancelled |= {"number": "", "scheduled_laps": "", "timestamp": "2024-04-26 03:00:00+00:00"}
    cancelled |= {"type": "FP2"}
    with path.open("w", newline="", encoding="utf-8") as out:
        writer = csv.DictWriter(out, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows([*rows, cancelled])
    return directory


def cancelled_row(store: FakeStore) -> SessionRow:
    rows = [r for r in store.table(Table.SESSIONS) if isinstance(r, SessionRow)]
    return next(r for r in rows if r.source_ref == "session_cancelled")


def test_backfill_leaves_a_cancelled_session_scheduled(dump_with_cancelled_session: Path) -> None:
    store = FakeStore()
    settings = SettingsStore(ReplayerSettings, StubSource({"live_season": 2025}))

    Backfill(CsvDumpReader(dump_with_cancelled_session), store, settings, StepClock()).run()

    row = cancelled_row(store)
    assert (row.status, row.number) == (SessionStatus.SCHEDULED, 0)


def test_live_replay_announces_a_cancelled_session_but_never_starts_it(
    dump_with_cancelled_session: Path,
) -> None:
    store = FakeStore()
    progress = MemoryProgress()
    settings = SettingsStore(ReplayerSettings, StubSource({"live_season": 2024}))

    LiveReplay(
        reader=CsvDumpReader(dump_with_cancelled_session),
        store=store,
        progress=progress,
        settings=settings,
        sleeper=RecordingSleeper(),
        clock=StepClock(),
    ).run()

    assert store.session_statuses[cancelled_row(store).id] == ["scheduled"]
    assert progress.position is not None
    assert progress.position.complete
