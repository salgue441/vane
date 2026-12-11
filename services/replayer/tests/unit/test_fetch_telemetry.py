"""Downloading a season's recordings, resumably."""

from pathlib import Path

import pytest

from vane_replayer.adapters.csv_dump import CsvDumpReader
from vane_replayer.adapters.openf1_cache import FileRecordingCache
from vane_replayer.app.catalog import Catalog
from vane_replayer.app.fetch_telemetry import FetchReport, fetch_telemetry
from vane_replayer.testing import WEEKEND_FIXTURE, SyntheticOpenF1

RACE_REF = "session_MyYzQgij"


def fetch(api: SyntheticOpenF1, root: Path, rounds: tuple[int, ...] = (5,)) -> FetchReport:
    catalog = Catalog(CsvDumpReader(WEEKEND_FIXTURE))
    return fetch_telemetry(api, FileRecordingCache(root), catalog, season=2024, rounds=rounds)


def test_a_round_is_downloaded_and_marked_finished(tmp_path: Path) -> None:
    api = SyntheticOpenF1()

    report = fetch(api, tmp_path)

    assert report.fetched == (5,)
    cache = FileRecordingCache(tmp_path)
    [meta] = cache.finished()
    assert (meta.session_ref, meta.session_key, meta.chunks) == (RACE_REF, 999001, 2)
    car = cache.read(999001, "car_data-000") + cache.read(999001, "car_data-001")
    assert len(car) == len(api.everything("car_data"))
    assert cache.read(999001, "stints") == api.everything("stints")


def test_telemetry_is_asked_for_in_windows_covering_the_race(tmp_path: Path) -> None:
    api = SyntheticOpenF1()

    fetch(api, tmp_path)

    windows = [window for endpoint, _, window in api.calls if endpoint == "car_data" and window]
    assert len(windows) == 2
    assert windows[0][0].isoformat() == "2024-04-21T07:03:00+00:00"
    assert windows[0][1] == windows[1][0]
    assert windows[1][1].isoformat() > "2024-04-21T07:11:21"


def test_a_second_run_downloads_nothing(tmp_path: Path) -> None:
    fetch(SyntheticOpenF1(), tmp_path)
    again = SyntheticOpenF1()

    report = fetch(again, tmp_path)

    assert report.already == (5,)
    assert report.fetched == ()
    assert again.calls == []


def test_an_interrupted_download_continues_where_it_stopped(tmp_path: Path) -> None:
    first = SyntheticOpenF1(fail_after=7)
    with pytest.raises(ConnectionError):
        fetch(first, tmp_path)
    assert FileRecordingCache(tmp_path).finished() == []

    second = SyntheticOpenF1()
    fetch(second, tmp_path)

    done = [(e, w) for e, _, w in first.calls[:7] if e != "sessions"]
    assert not [(e, w) for e, _, w in second.calls if (e, w) in done]
    assert len(FileRecordingCache(tmp_path).finished()) == 1


@pytest.mark.parametrize(
    ("api", "rounds", "reason"),
    [
        (SyntheticOpenF1(), (1,), "no race"),
        (SyntheticOpenF1(without=("sessions",)), (5,), "no matching session"),
        (SyntheticOpenF1(without=("laps",)), (5,), "no lap times"),
    ],
)
def test_a_round_that_cannot_be_fetched_is_reported(
    tmp_path: Path, api: SyntheticOpenF1, rounds: tuple[int, ...], reason: str
) -> None:
    report = fetch(api, tmp_path, rounds)

    assert report.fetched == ()
    [(number, why)] = report.skipped
    assert number == rounds[0]
    assert reason in why
    assert FileRecordingCache(tmp_path).finished() == []


def test_a_report_reads_as_a_line_per_outcome() -> None:
    report = FetchReport(fetched=(1,), already=(2,), skipped=((3, "no race in the dump"),))

    assert report.lines() == [
        "fetched rounds: 1",
        "already cached: 2",
        "skipped round 3: no race in the dump",
    ]
