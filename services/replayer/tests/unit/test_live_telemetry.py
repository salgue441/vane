"""A live replay with a downloaded recording, on the synthetic fixture."""

from collections.abc import Mapping
from pathlib import Path

import pytest

from vane_config.domain.store import SettingsStore
from vane_config.testing import StubSource
from vane_replayer.adapters.csv_dump import CsvDumpReader
from vane_replayer.adapters.openf1_cache import FileRecordingCache
from vane_replayer.app.catalog import Catalog
from vane_replayer.app.fetch_telemetry import fetch_telemetry
from vane_replayer.app.live import LiveReplay, LiveReport
from vane_replayer.app.recordings import Recording, load_recordings
from vane_replayer.domain.rows import RaceControlRow, StintRow
from vane_replayer.domain.settings import ReplayerSettings
from vane_replayer.domain.tables import Table
from vane_replayer.domain.telemetry import CAR_TOPIC, POSITION_TOPIC
from vane_replayer.testing import (
    WEEKEND_FIXTURE,
    FakePublisher,
    FakeStore,
    MemoryProgress,
    RecordingSleeper,
    ReplayInterrupted,
    StepClock,
    SyntheticOpenF1,
)

EXPECTED_MESSAGES = 80


@pytest.fixture(scope="module")
def recordings(tmp_path_factory: pytest.TempPathFactory) -> Mapping[str, Recording]:
    cache = FileRecordingCache(tmp_path_factory.mktemp("openf1"))
    catalog = Catalog(CsvDumpReader(WEEKEND_FIXTURE))
    fetch_telemetry(SyntheticOpenF1(), cache, catalog, season=2024, rounds=(5,))
    return load_recordings(cache)


class Replay:
    def __init__(self, recordings: Mapping[str, Recording]) -> None:
        self.recordings = recordings
        self.store = FakeStore()
        self.progress = MemoryProgress()
        self.publisher = FakePublisher()

    def run(
        self, sleeper: RecordingSleeper | None = None, publisher: FakePublisher | None = None
    ) -> LiveReport:
        return LiveReplay(
            reader=CsvDumpReader(WEEKEND_FIXTURE),
            store=self.store,
            progress=self.progress,
            settings=SettingsStore(ReplayerSettings, StubSource({"live_season": 2024})),
            sleeper=sleeper or RecordingSleeper(),
            clock=StepClock(),
            recordings=self.recordings,
            publisher=publisher or self.publisher,
        ).run()


def test_every_sample_is_published_once_in_time_order(
    recordings: Mapping[str, Recording],
) -> None:
    replay = Replay(recordings)

    report = replay.run()

    sent = replay.publisher.sent
    assert len(sent) == EXPECTED_MESSAGES == report.samples
    assert [s.at_ms for s in sent] == sorted(s.at_ms for s in sent)
    assert {s.topic for s in sent} == {CAR_TOPIC, POSITION_TOPIC}
    assert replay.publisher.unflushed == 0


def test_stints_messages_and_weather_are_written_to_the_database(
    recordings: Mapping[str, Recording],
) -> None:
    replay = Replay(recordings)

    replay.run()

    stints = [r for r in replay.store.table(Table.STINTS) if isinstance(r, StintRow)]
    assert sorted((s.lap_start, s.lap_end) for s in stints) == [(1, 2), (1, 5), (3, 5)]
    messages = replay.store.table(Table.RACE_CONTROL_MESSAGES)
    assert len(messages) == 5
    assert all(isinstance(m, RaceControlRow) for m in messages)
    assert len(replay.store.table(Table.WEATHER_SAMPLES)) == 3


def test_entries_exist_before_the_stints_that_refer_to_them(
    recordings: Mapping[str, Recording],
) -> None:
    replay = Replay(recordings)

    replay.run()

    seen: set[object] = set()
    for _, table, row_id in replay.store.log:
        if table is Table.STINTS:
            row = replay.store.rows[(table, row_id)]
            assert isinstance(row, StintRow)
            assert row.session_entry_id in seen
        seen.add(row_id)


def test_telemetry_is_published_alongside_the_laps_not_all_at_the_end(
    recordings: Mapping[str, Recording],
) -> None:
    replay = Replay(recordings)
    laps_when_published: list[int] = []

    class Watching(FakePublisher):
        def flush(self) -> None:
            laps_when_published.append(replay.store.writes("upsert", Table.LAPS))
            super().flush()

    replay.run(publisher=Watching())

    assert len(set(laps_when_published)) > 10


def test_a_restart_resumes_without_losing_a_sample(
    recordings: Mapping[str, Recording],
) -> None:
    complete = Replay(recordings)
    counting = RecordingSleeper()
    complete.run(counting)
    expected = {(s.topic, s.key, s.value["recorded_at"]) for s in complete.publisher.sent}

    for crash_after in range(1, len(counting.waits), max(1, len(counting.waits) // 12)):
        replay = Replay(recordings)
        with pytest.raises(ReplayInterrupted):
            replay.run(RecordingSleeper(crash_after=crash_after))
        replay.run()
        got = [(s.topic, s.key, s.value["recorded_at"]) for s in replay.publisher.sent]
        assert set(got) == expected, crash_after
        assert len(got) == len(expected), crash_after


def test_without_a_publisher_only_the_tables_are_loaded(
    recordings: Mapping[str, Recording], caplog: pytest.LogCaptureFixture
) -> None:
    replay = Replay(recordings)

    report = LiveReplay(
        reader=CsvDumpReader(WEEKEND_FIXTURE),
        store=replay.store,
        progress=replay.progress,
        settings=SettingsStore(ReplayerSettings, StubSource({"live_season": 2024})),
        sleeper=RecordingSleeper(),
        clock=StepClock(),
        recordings=recordings,
    ).run()

    assert report.samples == 0
    assert replay.store.table(Table.STINTS)
    assert "not published" in caplog.text


def test_a_recording_without_lap_times_is_ignored(tmp_path: Path) -> None:
    cache = FileRecordingCache(tmp_path)
    catalog = Catalog(CsvDumpReader(WEEKEND_FIXTURE))
    fetch_telemetry(SyntheticOpenF1(), cache, catalog, season=2024, rounds=(5,))
    cache.write(999001, "laps", [])
    replay = Replay(load_recordings(cache))

    report = replay.run()

    assert report.samples == 0
    assert replay.store.table(Table.STINTS) == []
