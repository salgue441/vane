"""Stints, race control messages and weather as timed database events."""

from collections.abc import Mapping, Sequence
from datetime import timedelta

import pytest

from vane_replayer.domain.events import Update, Upsert
from vane_replayer.domain.openf1 import entries_by_number, lap_times
from vane_replayer.domain.openf1_events import OpenF1Session, recorded_events
from vane_replayer.domain.rows import (
    RaceControlRow,
    SessionType,
    StintRow,
    WeatherRow,
)
from vane_replayer.domain.tables import Table
from vane_replayer.testing import make_entry, make_session, synthetic_records

ORIGIN = 1_000_000
RACE = make_session(session_type=SessionType.R)
ENTRIES = [make_entry(f"entry_{n}", RACE, grid=n, position=n) for n in (1, 4)]


def session(**records: Sequence[Mapping[str, object]]) -> OpenF1Session:
    times = lap_times(synthetic_records("laps"))
    assert times is not None
    return OpenF1Session(
        session_key=999001,
        session_id=RACE.id,
        entries=entries_by_number(ENTRIES),
        times=times,
        origin_ms=ORIGIN,
        stints=records.get("stints", synthetic_records("stints")),
        race_control=records.get("race_control", synthetic_records("race_control")),
        weather=records.get("weather", synthetic_records("weather")),
    )


def stint_events() -> list[Upsert | Update]:
    return [
        e
        for e in recorded_events(session())
        if (isinstance(e, Upsert) and isinstance(e.row, StintRow))
        or (isinstance(e, Update) and e.table is Table.STINTS)
    ]


def test_events_are_in_time_order() -> None:
    times = [e.at_ms for e in recorded_events(session())]

    assert times == sorted(times)


def test_a_stint_opens_with_its_first_lap_and_closes_with_its_last() -> None:
    opened = {
        (e.row.session_entry_id, e.row.stint_number): (e.at_ms, e.row)
        for e in stint_events()
        if isinstance(e, Upsert) and isinstance(e.row, StintRow)
    }
    closed = {e.row_id: (e.at_ms, e.changes) for e in stint_events() if isinstance(e, Update)}

    at_ms, row = opened[(ENTRIES[0].id, 2)]
    assert at_ms == ORIGIN + 200_000
    assert (row.compound, row.lap_start, row.lap_end, row.tyre_age_at_start) == ("HARD", 3, None, 0)
    assert closed[row.id] == (ORIGIN + 500_000, {"lap_end": 5})


def test_stints_of_a_car_nobody_drove_are_dropped() -> None:
    assert len([e for e in stint_events() if isinstance(e, Upsert)]) == 3


def test_a_stint_without_a_start_is_dropped_and_one_without_an_end_stays_open() -> None:
    records = [
        {"driver_number": 1, "stint_number": 1, "lap_start": None, "lap_end": 3},
        {"driver_number": 4, "stint_number": 1, "lap_start": 1, "lap_end": None, "compound": None},
    ]

    events = recorded_events(session(stints=records, race_control=[], weather=[]))

    assert [type(e) for e in events] == [Upsert]


def test_a_stint_beyond_the_known_laps_is_timed_at_the_ends_of_the_race() -> None:
    records = [{"driver_number": 1, "stint_number": 1, "lap_start": 40, "lap_end": 50}]

    events = recorded_events(session(stints=records, race_control=[], weather=[]))

    assert [e.at_ms for e in events] == [ORIGIN, ORIGIN + 501_000]


def test_a_repeated_stint_is_written_once() -> None:
    record = {"driver_number": 1, "stint_number": 1, "lap_start": 1, "lap_end": 2}

    events = recorded_events(session(stints=[record, record], race_control=[], weather=[]))

    assert len(events) == 2


def test_messages_are_replayed_at_their_time_and_never_before_the_session_starts() -> None:
    rows = [
        (e.at_ms, e.row)
        for e in recorded_events(session())
        if isinstance(e, Upsert) and isinstance(e.row, RaceControlRow)
    ]

    assert [at_ms - ORIGIN for at_ms, _ in rows] == [0, 0, 230_000, 370_000, 500_000]
    deployed = rows[2][1]
    assert (deployed.category, deployed.message, deployed.lap_number) == (
        "SafetyCar",
        "SAFETY CAR DEPLOYED",
        3,
    )
    assert deployed.session_id == RACE.id
    assert deployed.recorded_at - rows[0][1].recorded_at == timedelta(seconds=830)


def test_weather_keeps_exact_readings() -> None:
    rows = [
        e.row
        for e in recorded_events(session())
        if isinstance(e, Upsert) and isinstance(e.row, WeatherRow)
    ]

    assert len(rows) == 3
    assert str(rows[0].pressure_mbar) == "1012.30"
    assert str(rows[1].track_temperature_c) == "33.24"
    assert rows[0].rainfall is False


@pytest.mark.parametrize("kind", ["race_control", "weather"])
def test_a_record_without_a_time_is_dropped(kind: str) -> None:
    broken = [{"date": None, "message": "X", "category": "Other"}]
    records = {"stints": [], "race_control": [], "weather": [], kind: broken}

    assert recorded_events(session(**records)) == []


def test_missing_readings_stay_missing() -> None:
    record = {"date": "2024-04-21T07:03:00+00:00", "rainfall": None, "air_temperature": None}

    [event] = recorded_events(session(stints=[], race_control=[], weather=[record]))

    assert isinstance(event, Upsert)
    assert isinstance(event.row, WeatherRow)
    assert event.row.air_temperature_c is None
    assert event.row.wind_direction_deg is None


def test_ids_are_stable_and_unique() -> None:
    first = [e.row.id for e in recorded_events(session()) if isinstance(e, Upsert)]
    second = [e.row.id for e in recorded_events(session()) if isinstance(e, Upsert)]

    assert first == second
    assert len(set(first)) == len(first)
