"""OpenF1 sessions and drivers mapped to our ids, on the synthetic fixture."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from vane_replayer.adapters.csv_dump import CsvDumpReader
from vane_replayer.app.catalog import Catalog
from vane_replayer.domain.openf1 import (
    entries_by_number,
    lap_times,
    match_session,
    parse_sessions,
    parse_time,
)
from vane_replayer.domain.rows import SessionEntryRow, SessionRow, SessionType
from vane_replayer.testing import SYNTHETIC_OPENF1, WEEKEND_FIXTURE, synthetic_records

START = datetime(2024, 4, 21, 7, 3, tzinfo=UTC)


def at(seconds: float) -> datetime:
    return START + timedelta(seconds=seconds)


@pytest.fixture(scope="module")
def weekend() -> tuple[dict[SessionType, SessionRow], list[SessionEntryRow]]:
    catalog = Catalog(CsvDumpReader(WEEKEND_FIXTURE))
    scope = catalog.scope(lambda year: year == 2024)
    sessions = {s.type: s for s in catalog.session_rows(scope, finished=True)}
    race = sessions[SessionType.R]
    entries = [e for e in catalog.entry_rows(scope, is_final=True) if e.session_id == race.id]
    return sessions, entries


def test_the_fixture_is_marked_synthetic() -> None:
    assert Path(SYNTHETIC_OPENF1, "README.md").read_text().startswith("# SYNTHETIC")


@pytest.mark.parametrize(
    ("session_type", "key"), [(SessionType.R, 999001), (SessionType.SR, 999000)]
)
def test_a_session_is_matched_by_kind_and_date(
    weekend: tuple[dict[SessionType, SessionRow], list[SessionEntryRow]],
    session_type: SessionType,
    key: int,
) -> None:
    candidates = parse_sessions(synthetic_records("sessions"))

    found = match_session(weekend[0][session_type], candidates)

    assert found is not None
    assert found.session_key == key


def test_a_session_far_from_every_candidate_has_no_match(
    weekend: tuple[dict[SessionType, SessionRow], list[SessionEntryRow]],
) -> None:
    race = replace(weekend[0][SessionType.R], starts_at=datetime(2024, 4, 1, tzinfo=UTC))

    assert match_session(race, parse_sessions(synthetic_records("sessions"))) is None


@pytest.mark.parametrize("session_type", [SessionType.Q1, SessionType.FP1])
def test_only_races_and_sprints_are_matched(
    weekend: tuple[dict[SessionType, SessionRow], list[SessionEntryRow]],
    session_type: SessionType,
) -> None:
    candidates = parse_sessions(synthetic_records("sessions"))

    assert match_session(weekend[0][session_type], candidates) is None


def test_a_cancelled_or_undated_session_has_no_match(
    weekend: tuple[dict[SessionType, SessionRow], list[SessionEntryRow]],
) -> None:
    race = weekend[0][SessionType.R]
    candidates = parse_sessions(synthetic_records("sessions"))

    assert match_session(replace(race, starts_at=None), candidates) is None
    assert match_session(race, [replace(c, cancelled=True) for c in candidates]) is None


def test_a_driver_number_resolves_to_the_entry_with_that_car(
    weekend: tuple[dict[SessionType, SessionRow], list[SessionEntryRow]],
) -> None:
    entries = weekend[1]

    found = entries_by_number(entries)

    assert found[1].car_number == 1
    assert found[4].car_number == 4
    assert found[1].driver_id != found[4].driver_id
    assert 99 not in found
    assert entries_by_number([replace(entries[0], car_number=None)]) == {}


def test_the_race_starts_when_the_first_lap_does() -> None:
    times = lap_times(synthetic_records("laps"))

    assert times is not None
    assert times.race_start == START
    assert times.race_end == at(501)


@pytest.mark.parametrize(
    ("driver", "seconds", "lap"),
    [
        (1, -1, None),
        (1, 0, 1),
        (1, 99.9, 1),
        (1, 100, 2),
        (4, 100, 1),
        (1, 499.9, 5),
        (1, 500, None),
        (99, 50, None),
    ],
)
def test_a_moment_belongs_to_the_lap_the_driver_was_on(
    driver: int, seconds: float, lap: int | None
) -> None:
    times = lap_times(synthetic_records("laps"))

    assert times is not None
    assert times.lap_at(driver, at(seconds)) == lap


def test_lap_boundaries_are_known_per_driver() -> None:
    times = lap_times(synthetic_records("laps"))

    assert times is not None
    assert times.start_of(4, 3) == at(201)
    assert times.end_of(4, 5) == at(501)
    assert times.start_of(4, 9) is None
    assert times.end_of(99, 1) is None


def test_missing_times_are_tolerated() -> None:
    laps: list[dict[str, object]] = [
        {"driver_number": 1, "lap_number": 1, "date_start": None, "lap_duration": None},
        {"driver_number": 1, "lap_number": 2, "date_start": at(0).isoformat()},
        {"driver_number": 1, "lap_number": 3, "date_start": at(100).isoformat()},
    ]

    times = lap_times(laps)

    assert times is not None
    assert times.race_start == at(0)
    assert times.lap_at(1, at(150)) == 3
    assert times.end_of(1, 3) == at(220)


def test_without_any_lap_time_there_is_no_timebase() -> None:
    assert lap_times([]) is None
    assert lap_times([{"driver_number": 1, "lap_number": 1, "date_start": None}]) is None


@pytest.mark.parametrize("text", ["2024-04-21T07:03:00+00:00", "2024-04-21T07:03:00"])
def test_a_time_without_a_zone_is_utc(text: str) -> None:
    assert parse_time(text) == START


@pytest.mark.parametrize("value", [None, "", "later", 5])
def test_an_unusable_time_is_none(value: object) -> None:
    assert parse_time(value) is None
