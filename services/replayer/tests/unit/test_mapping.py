from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from vane_replayer.domain import mapping
from vane_replayer.domain.ids import derive_id
from vane_replayer.domain.rows import (
    CircuitRow,
    DriverRow,
    DriverStandingRow,
    EntryStatus,
    LapRow,
    PitStopRow,
    RoundRow,
    SeasonRow,
    SessionEntryRow,
    SessionRow,
    SessionStatus,
    SessionType,
    TeamRow,
    TeamStandingRow,
)
from vane_replayer.domain.source import (
    SourceCircuit,
    SourceDriver,
    SourceDriverStanding,
    SourceLap,
    SourcePitStop,
    SourceRound,
    SourceRoundEntry,
    SourceSeason,
    SourceSession,
    SourceSessionEntry,
    SourceTeam,
    SourceTeamDriver,
    SourceTeamStanding,
)

SEASONS = {"75": "season_MNVuvgwN"}
CIRCUITS = {"62": "circuit_UZRLsrE2"}
ROUNDS = {"1106": "round_Mzir85pu"}
SESSIONS = {"4619": "session_MyYzQgij"}
ENTRIES = {"45678": "sessionentry_iwD4y1uV"}
DRIVERS = {"831": "driver_WqMAI78W"}
TEAMS = {"191": "team_LjEBz7Xq"}


def test_circuit() -> None:
    source = SourceCircuit.from_row(
        {
            "id": "62",
            "api_id": "circuit_UZRLsrE2",
            "country": "China",
            "country_code": "CHN",
            "locality": "Shanghai",
            "name": "Shanghai International Circuit",
            "reference": "shanghai",
        }
    )

    assert mapping.map_circuit(source) == CircuitRow(
        id=derive_id("circuit_UZRLsrE2"),
        source_ref="circuit_UZRLsrE2",
        reference="shanghai",
        name="Shanghai International Circuit",
        locality="Shanghai",
        country="China",
        country_code="CHN",
    )


def test_driver_maps_missing_values_to_none() -> None:
    source = SourceDriver.from_row(
        {
            "id": "1",
            "api_id": "driver_NNme7ruE",
            "abbreviation": "",
            "date_of_birth": "",
            "forename": "Nino",
            "nationality": "",
            "permanent_car_number": "",
            "reference": "farina",
            "surname": "Farina",
        }
    )

    row = mapping.map_driver(source)

    assert row == DriverRow(
        id=derive_id("driver_NNme7ruE"),
        source_ref="driver_NNme7ruE",
        reference="farina",
        forename="Nino",
        surname="Farina",
        abbreviation=None,
        nationality=None,
        permanent_number=None,
        date_of_birth=None,
    )


def test_driver_maps_present_values() -> None:
    source = SourceDriver.from_row(
        {
            "id": "763",
            "api_id": "driver_x",
            "abbreviation": "ALO",
            "date_of_birth": "1981-07-29",
            "forename": "Fernando",
            "nationality": "Spanish",
            "permanent_car_number": "14",
            "reference": "alonso",
            "surname": "Alonso",
        }
    )

    row = mapping.map_driver(source)

    assert (row.abbreviation, row.nationality, row.permanent_number) == ("ALO", "Spanish", 14)
    assert row.date_of_birth == date(1981, 7, 29)


def test_team() -> None:
    source = SourceTeam.from_row(
        {
            "id": "6",
            "api_id": "team_LjEBz7Xq",
            "name": "Ferrari",
            "nationality": "",
            "reference": "ferrari",
        }
    )

    assert mapping.map_team(source) == TeamRow(
        id=derive_id("team_LjEBz7Xq"),
        source_ref="team_LjEBz7Xq",
        reference="ferrari",
        name="Ferrari",
        nationality=None,
    )


def test_season() -> None:
    source = SourceSeason.from_row({"id": "75", "api_id": "season_MNVuvgwN", "year": "2024"})

    assert mapping.map_season(source) == SeasonRow(
        id=derive_id("season_MNVuvgwN"), source_ref="season_MNVuvgwN", year=2024
    )


def round_source(**overrides: str) -> SourceRound:
    row = {
        "id": "1106",
        "api_id": "round_Mzir85pu",
        "circuit_id": "62",
        "date": "2024-04-21",
        "is_cancelled": "f",
        "name": "Chinese Grand Prix",
        "number": "5",
        "season_id": "75",
    }
    return SourceRound.from_row({**row, **overrides})


def test_round_links_season_and_circuit() -> None:
    row = mapping.map_round(round_source(), seasons=SEASONS, circuits=CIRCUITS, number=5)

    assert row == RoundRow(
        id=derive_id("round_Mzir85pu"),
        source_ref="round_Mzir85pu",
        season_id=derive_id("season_MNVuvgwN"),
        circuit_id=derive_id("circuit_UZRLsrE2"),
        number=5,
        name="Chinese Grand Prix",
        race_date=date(2024, 4, 21),
        is_cancelled=False,
    )


def test_round_numbers_fall_back_to_date_order_within_the_season() -> None:
    rounds = [
        round_source(id="1", number="1", date="2026-03-01"),
        round_source(id="2", number="", date="2026-04-19", is_cancelled="t"),
        round_source(id="3", number="3", date="2026-05-01"),
        round_source(id="4", number="", date="2025-01-01", season_id="74"),
    ]

    assert mapping.resolve_round_numbers(rounds) == {"1": 1, "2": 2, "3": 3, "4": 1}


def session_source(**overrides: str) -> SourceSession:
    row = {
        "id": "4619",
        "api_id": "session_MyYzQgij",
        "is_cancelled": "f",
        "number": "9",
        "round_id": "1106",
        "scheduled_laps": "56",
        "timestamp": "2024-04-21 07:00:00+00:00",
        "type": "R",
    }
    return SourceSession.from_row({**row, **overrides})


def test_session_carries_the_requested_status() -> None:
    row = mapping.map_session(session_source(), rounds=ROUNDS, status=SessionStatus.SCHEDULED)

    assert row == SessionRow(
        id=derive_id("session_MyYzQgij"),
        source_ref="session_MyYzQgij",
        round_id=derive_id("round_Mzir85pu"),
        type=SessionType.R,
        number=9,
        starts_at=datetime(2024, 4, 21, 7, tzinfo=UTC),
        scheduled_laps=56,
        status=SessionStatus.SCHEDULED,
    )


def test_cancelled_session_without_number_is_numbered_zero() -> None:
    row = mapping.map_session(
        session_source(number="", scheduled_laps="", is_cancelled="t"),
        rounds=ROUNDS,
        status=SessionStatus.SCHEDULED,
    )

    assert (row.number, row.scheduled_laps) == (0, None)


def entry_source(**overrides: str) -> SourceSessionEntry:
    row = {
        "id": "45678",
        "api_id": "sessionentry_iwD4y1uV",
        "fastest_lap_rank": "2",
        "grid": "1",
        "is_classified": "t",
        "laps_completed": "56",
        "points": "25",
        "position": "1",
        "round_entry_id": "26360",
        "session_id": "4619",
        "status": "0",
        "time": "01:40:52.554",
    }
    return SourceSessionEntry.from_row({**row, **overrides})


def parties() -> dict[str, mapping.EntryParties]:
    round_entries = [
        SourceRoundEntry.from_row(
            {"id": "26360", "car_number": "1", "round_id": "1106", "team_driver_id": "3529"}
        ),
        SourceRoundEntry.from_row(
            {"id": "26361", "car_number": "", "round_id": "1106", "team_driver_id": "3529"}
        ),
    ]
    team_drivers = [SourceTeamDriver.from_row({"id": "3529", "driver_id": "831", "team_id": "191"})]
    return mapping.entry_parties(round_entries, team_drivers, drivers=DRIVERS, teams=TEAMS)


def test_session_entry_final_state() -> None:
    row = mapping.map_session_entry(
        entry_source(), sessions=SESSIONS, parties=parties(), is_final=True
    )

    assert row == SessionEntryRow(
        id=derive_id("sessionentry_iwD4y1uV"),
        source_ref="sessionentry_iwD4y1uV",
        session_id=derive_id("session_MyYzQgij"),
        driver_id=derive_id("driver_WqMAI78W"),
        team_id=derive_id("team_LjEBz7Xq"),
        car_number=1,
        grid=1,
        position=1,
        is_classified=True,
        status=EntryStatus.FINISHED,
        points=Decimal(25),
        time_ms=6_052_554,
        laps_completed=56,
        fastest_lap_rank=2,
        is_final=True,
    )


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("0", EntryStatus.FINISHED),
        ("1", EntryStatus.LAPPED),
        ("10", EntryStatus.ACCIDENT),
        ("11", EntryStatus.RETIRED),
        ("20", EntryStatus.DISQUALIFIED),
        ("30", EntryStatus.DID_NOT_START),
        ("40", EntryStatus.DID_NOT_QUALIFY),
        ("41", EntryStatus.DID_NOT_PREQUALIFY),
        ("", None),
    ],
)
def test_entry_status_codes(code: str, expected: EntryStatus | None) -> None:
    row = mapping.map_session_entry(
        entry_source(status=code), sessions=SESSIONS, parties=parties(), is_final=True
    )

    assert row.status == expected


def test_unknown_entry_status_code_is_an_error() -> None:
    with pytest.raises(ValueError, match="status code 99"):
        mapping.map_session_entry(
            entry_source(status="99"), sessions=SESSIONS, parties=parties(), is_final=True
        )


def test_fastest_lap_rank_zero_means_no_rank() -> None:
    row = mapping.map_session_entry(
        entry_source(fastest_lap_rank="0"), sessions=SESSIONS, parties=parties(), is_final=True
    )

    assert row.fastest_lap_rank is None


def test_session_entry_keeps_missing_values_null() -> None:
    row = mapping.map_session_entry(
        entry_source(
            round_entry_id="26361",
            grid="",
            points="",
            position="",
            time="",
            laps_completed="",
            is_classified="",
            fastest_lap_rank="",
        ),
        sessions=SESSIONS,
        parties=parties(),
        is_final=False,
    )

    assert (row.car_number, row.grid, row.points, row.position, row.time_ms) == (
        None,
        None,
        None,
        None,
        None,
    )
    assert (row.laps_completed, row.is_classified, row.fastest_lap_rank) == (None, None, None)
    assert row.is_final is False


def lap_source(**overrides: str) -> SourceLap:
    row = {
        "id": "585611",
        "api_id": "lap_iPbHjAmY",
        "is_deleted": "f",
        "number": "1",
        "position": "1",
        "session_entry_id": "45678",
        "time": "00:01:41.528",
    }
    return SourceLap.from_row({**row, **overrides})


def test_lap() -> None:
    row = mapping.map_lap(lap_source(), entries=ENTRIES, number=1)

    assert row == LapRow(
        id=derive_id("lap_iPbHjAmY"),
        source_ref="lap_iPbHjAmY",
        session_entry_id=derive_id("sessionentry_iwD4y1uV"),
        lap_number=1,
        position=1,
        lap_time_ms=101_528,
        is_deleted=False,
    )


def test_lap_without_time_or_position_is_kept_with_nulls() -> None:
    row = mapping.map_lap(
        lap_source(time="", position="", is_deleted="t"), entries=ENTRIES, number=7
    )

    assert (row.lap_time_ms, row.position, row.is_deleted, row.lap_number) == (None, None, True, 7)


def test_pit_stop() -> None:
    source = SourcePitStop.from_row(
        {
            "id": "10699",
            "api_id": "pitstop_uN5XjoHe",
            "duration": "00:00:22.456",
            "lap_id": "585623",
            "local_timestamp": "15:25:33",
            "number": "1",
            "session_entry_id": "45678",
        }
    )

    assert mapping.map_pit_stop(source, entries=ENTRIES, lap_number=12) == PitStopRow(
        id=derive_id("pitstop_uN5XjoHe"),
        source_ref="pitstop_uN5XjoHe",
        session_entry_id=derive_id("sessionentry_iwD4y1uV"),
        lap_number=12,
        stop_number=1,
        duration_ms=22_456,
        local_time="15:25:33",
    )


PLACES = {
    "4627": mapping.SessionPlace(round_api_id="round_Mzir85pu", season_api_id="season_MNVuvgwN")
}
STANDING_SESSIONS = {"4627": "session_race"}


def test_driver_standing_id_derives_from_session_and_driver() -> None:
    source = SourceDriverStanding.from_row(
        {
            "id": "459756",
            "driver_id": "831",
            "points": "85",
            "position": "1",
            "session_id": "4627",
            "win_count": "3",
        }
    )

    row = mapping.map_driver_standing(
        source, places=PLACES, sessions=STANDING_SESSIONS, drivers=DRIVERS
    )

    ref = "driverchampionship:session_race:driver_WqMAI78W"
    assert row == DriverStandingRow(
        id=derive_id(ref),
        source_ref=ref,
        season_id=derive_id("season_MNVuvgwN"),
        round_id=derive_id("round_Mzir85pu"),
        driver_id=derive_id("driver_WqMAI78W"),
        points=Decimal(85),
        position=1,
        wins=3,
    )


def test_team_standing_with_no_position() -> None:
    source = SourceTeamStanding.from_row(
        {
            "id": "210538",
            "team_id": "191",
            "points": "155.5",
            "position": "",
            "session_id": "4627",
            "win_count": "0",
        }
    )

    row = mapping.map_team_standing(source, places=PLACES, sessions=STANDING_SESSIONS, teams=TEAMS)

    assert row == TeamStandingRow(
        id=derive_id("teamchampionship:session_race:team_LjEBz7Xq"),
        source_ref="teamchampionship:session_race:team_LjEBz7Xq",
        season_id=derive_id("season_MNVuvgwN"),
        round_id=derive_id("round_Mzir85pu"),
        team_id=derive_id("team_LjEBz7Xq"),
        points=Decimal("155.5"),
        position=None,
        wins=0,
    )


def test_session_places_link_sessions_to_round_and_season() -> None:
    rounds = [round_source()]
    sessions = [session_source()]

    places = mapping.session_places(sessions, rounds, round_ids=ROUNDS, season_ids=SEASONS)

    assert places == {
        "4619": mapping.SessionPlace(round_api_id="round_Mzir85pu", season_api_id="season_MNVuvgwN")
    }


def test_api_ids_indexes_records_by_source_id() -> None:
    sources = [
        SourceSeason.from_row({"id": "1", "api_id": "a", "year": "1950"}),
        SourceSeason.from_row({"id": "2", "api_id": "b", "year": "1951"}),
    ]

    assert mapping.api_ids(sources) == {"1": "a", "2": "b"}
