from decimal import Decimal

from hypothesis import given
from hypothesis import strategies as st

from vane_replayer.domain.events import Event, Update, Upsert
from vane_replayer.domain.ids import derive_id
from vane_replayer.domain.rows import (
    DriverStandingRow,
    LapRow,
    PitStopRow,
    SessionEntryRow,
    SessionRow,
    SessionStatus,
    SessionType,
)
from vane_replayer.domain.tables import Table
from vane_replayer.domain.timeline import (
    FINALISATION_DELAY_MS,
    SessionData,
    build_timeline,
)
from vane_replayer.testing import make_entry, make_lap, make_pit_stop, make_session

ORIGIN = 1_000_000


def standing(session: SessionRow) -> DriverStandingRow:
    return DriverStandingRow(
        id=derive_id("standing"),
        source_ref="standing",
        season_id=derive_id("season"),
        round_id=session.round_id,
        driver_id=derive_id("driver"),
        points=Decimal(25),
        position=1,
        wins=1,
    )


def race(
    laps_of: dict[str, list[int | None]],
    *,
    pits: dict[str, list[int]] | None = None,
    session_type: SessionType = SessionType.R,
) -> SessionData:
    session = make_session(session_type=session_type)
    entries = [
        make_entry(ref, session, grid=index + 1, position=index + 1)
        for index, ref in enumerate(laps_of)
    ]
    by_ref = {entry.source_ref: entry for entry in entries}
    laps = [
        make_lap(by_ref[ref], number, time, position=index + 1)
        for index, (ref, times) in enumerate(laps_of.items())
        for number, time in enumerate(times, start=1)
    ]
    pit_stops = [
        make_pit_stop(by_ref[ref], stop, lap)
        for ref, lap_numbers in (pits or {}).items()
        for stop, lap in enumerate(lap_numbers, start=1)
    ]
    return SessionData(
        session=session,
        entries=entries,
        laps=laps,
        pit_stops=pit_stops,
        standings=[standing(session)] if session_type is SessionType.R else [],
    )


def lap_events(events: list[Event]) -> list[Upsert]:
    return [e for e in events if isinstance(e, Upsert) and isinstance(e.row, LapRow)]


def test_session_goes_live_then_entries_are_inserted_unclassified() -> None:
    data = race({"a": [90_000], "b": [91_000]})

    events = build_timeline(data, ORIGIN)

    first = events[0]
    assert isinstance(first, Update)
    assert (first.table, first.row_id, first.at_ms) == (Table.SESSIONS, data.session.id, ORIGIN)
    assert first.changes == {"status": SessionStatus.LIVE}
    inserted = [e for e in events[1:3] if isinstance(e, Upsert)]
    assert [type(e.row) for e in inserted] == [SessionEntryRow, SessionEntryRow]
    for event in inserted:
        row = event.row
        assert isinstance(row, SessionEntryRow)
        assert row.grid is not None
        assert (row.position, row.status, row.points, row.time_ms) == (None, None, None, None)
        assert (row.is_classified, row.laps_completed, row.fastest_lap_rank) == (None, None, None)
        assert row.is_final is False


def test_laps_are_ordered_by_cumulative_elapsed_time() -> None:
    data = race({"a": [100, 100, 100], "b": [90, 90, 90]})

    events = build_timeline(data, ORIGIN)

    emitted = [
        (e.row.source_ref, e.at_ms - ORIGIN)
        for e in lap_events(events)
        if isinstance(e.row, LapRow)
    ]
    assert emitted == [
        ("lap_b_1", 90),
        ("lap_a_1", 100),
        ("lap_b_2", 180),
        ("lap_a_2", 200),
        ("lap_b_3", 270),
        ("lap_a_3", 300),
    ]


def test_ties_in_elapsed_time_are_broken_by_position() -> None:
    data = race({"a": [100], "b": [100]})

    events = build_timeline(data, ORIGIN)

    laps = [e.row for e in lap_events(events) if isinstance(e.row, LapRow)]
    assert [lap.position for lap in laps] == [1, 2]


def test_pit_stop_is_emitted_right_after_its_lap() -> None:
    data = race({"a": [100, 100, 100]}, pits={"a": [2]})

    events = build_timeline(data, ORIGIN)

    rows = [e.row for e in events if isinstance(e, Upsert)]
    index = next(i for i, row in enumerate(rows) if isinstance(row, PitStopRow))
    previous = rows[index - 1]
    assert isinstance(previous, LapRow)
    assert previous.lap_number == 2
    pit_event = next(e for e in events if isinstance(e, Upsert) and isinstance(e.row, PitStopRow))
    assert pit_event.at_ms == ORIGIN + 200


def test_pit_stop_without_a_matching_lap_is_emitted_before_classification() -> None:
    data = race({"a": [100, 100]}, pits={"a": [9]})

    events = build_timeline(data, ORIGIN)

    kinds = [type(e.row).__name__ if isinstance(e, Upsert) else e.table for e in events]
    assert kinds.index("PitStopRow") > max(i for i, k in enumerate(kinds) if k == "LapRow")
    assert kinds.index("PitStopRow") < kinds.index(Table.SESSION_ENTRIES)


def test_lap_without_a_time_is_kept_and_reuses_the_previous_lap_time() -> None:
    data = race({"a": [100, None, 100]})

    events = build_timeline(data, ORIGIN)

    times = [
        (e.row.lap_number, e.at_ms - ORIGIN)
        for e in lap_events(events)
        if isinstance(e.row, LapRow)
    ]
    assert times == [(1, 100), (2, 200), (3, 300)]
    laps = [e.row for e in lap_events(events) if isinstance(e.row, LapRow)]
    assert laps[1].lap_time_ms is None


def test_first_lap_without_a_time_takes_no_time() -> None:
    data = race({"a": [None, 100]})

    events = build_timeline(data, ORIGIN)

    times = [
        (e.row.lap_number, e.at_ms - ORIGIN)
        for e in lap_events(events)
        if isinstance(e.row, LapRow)
    ]
    assert times == [(1, 0), (2, 100)]


def test_classification_follows_the_last_lap_then_the_session_finishes() -> None:
    data = race({"a": [100, 100], "b": [110, 110]})

    events = build_timeline(data, ORIGIN)

    last_lap = max(
        i for i, e in enumerate(events) if isinstance(e, Upsert) and isinstance(e.row, LapRow)
    )
    classification = [
        (i, e)
        for i, e in enumerate(events)
        if isinstance(e, Update) and e.table is Table.SESSION_ENTRIES and "position" in e.changes
    ]
    assert len(classification) == 2
    assert all(i > last_lap for i, _ in classification)
    final = classification[0][1]
    assert final.at_ms == ORIGIN + 220
    assert final.changes["status"] == data.entries[0].status
    assert final.changes["points"] == data.entries[0].points
    assert final.changes["time_ms"] == data.entries[0].time_ms
    assert "is_final" not in final.changes
    finished = [
        (i, e)
        for i, e in enumerate(events)
        if isinstance(e, Update)
        and e.table is Table.SESSIONS
        and e.changes["status"] is SessionStatus.FINISHED
    ]
    assert len(finished) == 1
    assert finished[0][0] > classification[-1][0]


def test_entries_become_final_after_a_delay() -> None:
    data = race({"a": [100]})

    events = build_timeline(data, ORIGIN)

    finals = [e for e in events if isinstance(e, Update) and e.changes == {"is_final": True}]
    assert [(e.row_id, e.at_ms) for e in finals] == [
        (data.entries[0].id, ORIGIN + 100 + FINALISATION_DELAY_MS)
    ]
    assert events.index(finals[0]) > next(
        i
        for i, e in enumerate(events)
        if isinstance(e, Update) and e.changes.get("status") is SessionStatus.FINISHED
    )


def test_standings_follow_finalisation_after_a_race() -> None:
    data = race({"a": [100]})

    events = build_timeline(data, ORIGIN)

    last = events[-1]
    assert isinstance(last, Upsert)
    assert isinstance(last.row, DriverStandingRow)
    assert last.at_ms == ORIGIN + 100 + FINALISATION_DELAY_MS


def test_no_standings_after_other_sessions() -> None:
    data = race({"a": [100]}, session_type=SessionType.Q1)

    events = build_timeline(data, ORIGIN)

    assert not any(isinstance(e, Upsert) and isinstance(e.row, DriverStandingRow) for e in events)


def test_session_without_laps_still_goes_live_and_finishes() -> None:
    data = race({"a": []})

    events = build_timeline(data, ORIGIN)

    statuses = [
        e.changes["status"]
        for e in events
        if isinstance(e, Update) and "status" in e.changes and e.table is Table.SESSIONS
    ]
    assert statuses == [SessionStatus.LIVE, SessionStatus.FINISHED]


@given(
    st.dictionaries(
        st.sampled_from(["a", "b", "c", "d"]),
        st.lists(st.one_of(st.none(), st.integers(1, 200_000)), max_size=12),
        min_size=1,
    )
)
def test_timeline_properties(laps_of: dict[str, list[int | None]]) -> None:
    data = race(laps_of)

    events = build_timeline(data, ORIGIN)

    assert [e.at_ms for e in events] == sorted(e.at_ms for e in events)
    emitted = [e.row for e in lap_events(events) if isinstance(e.row, LapRow)]
    assert len(emitted) == sum(len(times) for times in laps_of.values())
    per_entry: dict[object, list[int]] = {}
    for lap in emitted:
        per_entry.setdefault(lap.session_entry_id, []).append(lap.lap_number)
    for numbers in per_entry.values():
        assert numbers == sorted(numbers)
        assert len(set(numbers)) == len(numbers)
    session_updates = [
        e.changes["status"] for e in events if isinstance(e, Update) and e.table is Table.SESSIONS
    ]
    assert session_updates == [SessionStatus.LIVE, SessionStatus.FINISHED]
    last_lap = max((i for i, e in enumerate(events) if e in lap_events(events)), default=-1)
    first_classification = next(
        i for i, e in enumerate(events) if isinstance(e, Update) and "position" in e.changes
    )
    assert first_classification > last_lap
