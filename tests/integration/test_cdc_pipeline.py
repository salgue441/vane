"""CDC path: Postgres -> Debezium Server -> Redpanda, observed on the wire.

Set ``VANE_UPDATE_FIXTURES=1`` to rewrite the envelopes under
``tests/fixtures/cdc/`` from what the running stack produces.
"""

import json
import os
import re
import uuid
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

import psycopg
import pytest

from tests.integration.conftest import Message

pytestmark = pytest.mark.integration

FIXTURE_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "cdc"
EPOCH = date(1970, 1, 1)
TIMESTAMPTZ = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,6})?Z$")

Pg = psycopg.Connection[tuple[Any, ...]]
Collect = Callable[..., list[Message]]


def _id(n: int) -> str:
    return str(uuid.UUID(int=n))


def _save(name: str, message: Message) -> None:
    if os.environ.get("VANE_UPDATE_FIXTURES") != "1":
        return
    FIXTURE_DIR.mkdir(parents=True, exist_ok=True)
    body = {"topic": message.topic, "key": message.key, "value": message.value}
    (FIXTURE_DIR / f"{name}.json").write_text(json.dumps(body, indent=2, sort_keys=True) + "\n")


def _after(weekend: dict[str, Message], table: str) -> dict[str, Any]:
    value = weekend[table].value
    assert value is not None
    after: dict[str, Any] = value["after"]
    return after


def _for_id(messages: list[Message], row_id: str) -> list[Message]:
    return [m for m in messages if m.key == {"id": row_id}]


@pytest.mark.usefixtures("stack")
def test_circuit_lifecycle_emits_create_update_delete_without_tombstone(
    pg: Pg, collect: Collect
) -> None:
    circuit = _id(0xC1)
    pg.execute(
        "insert into f1.circuits (id, source_ref, reference, name, locality, country,"
        " country_code, created_at, updated_at)"
        " values (%s, 'circuit-1', 'test_ring', 'Test Ring', 'Testville', 'Utopia', 'UT',"
        " '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')",
        (circuit,),
    )
    pg.execute("update f1.circuits set name = 'Test Ring GP' where id = %s", (circuit,))
    pg.execute("delete from f1.circuits where id = %s", (circuit,))

    messages = _for_id(
        collect(
            ["vane.f1.circuits"],
            lambda got: len(_for_id(got, circuit)) >= 4,
        ),
        circuit,
    )

    assert [m.value["op"] if m.value else None for m in messages] == ["c", "u", "d"]
    created, updated, deleted = messages
    assert created.value is not None
    assert updated.value is not None
    assert deleted.value is not None
    assert created.value["before"] is None
    assert created.value["after"]["name"] == "Test Ring"
    assert updated.value["before"]["name"] == "Test Ring"
    assert updated.value["after"]["name"] == "Test Ring GP"
    assert deleted.value["before"]["name"] == "Test Ring GP"
    assert deleted.value["after"] is None
    assert created.value["source"]["table"] == "circuits"
    assert created.value["source"]["lsn"] < updated.value["source"]["lsn"]

    _save("circuits.c", created)
    _save("circuits.u", updated)
    _save("circuits.d", deleted)


def _insert_race_weekend(pg: Pg) -> None:
    """Insert one synthetic row per table, wiring every foreign key."""
    stamp = "'2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z'"
    base = "id, source_ref, created_at, updated_at"
    rows = [
        ("seasons", "year", "2031", 0x10),
        ("circuits", "reference, name", "'ring_two', 'Ring Two'", 0x11),
        ("teams", "reference, name, nationality", "'team_x', 'Team X', 'Utopian'", 0x12),
        (
            "drivers",
            "reference, forename, surname, abbreviation, nationality, permanent_number,"
            " date_of_birth",
            "'ada_tester', 'Ada', 'Tester', 'TST', 'Utopian', 7, '1985-03-14'",
            0x13,
        ),
    ]
    for table, cols, vals, n in rows:
        pg.execute(
            f"insert into f1.{table} ({base}, {cols}) values ('{_id(n)}', '{table}-{n}', {stamp},"
            f" {vals})"
        )
    statements = [
        (
            "rounds",
            0x14,
            f"'{_id(0x10)}', '{_id(0x11)}', 3, 'Test Grand Prix', '2031-03-16', false",
            "season_id, circuit_id, number, name, race_date, is_cancelled",
        ),
        (
            "sessions",
            0x15,
            f"'{_id(0x14)}', 'R', 1, '2031-03-16T15:00:00+02:00', 57, 'scheduled'",
            "round_id, type, number, starts_at, scheduled_laps, status",
        ),
        (
            "session_entries",
            0x16,
            f"'{_id(0x15)}', '{_id(0x13)}', '{_id(0x12)}', 7, 3, null, true, 'finished',"
            " 12.50, 5400123, null, null, false",
            "session_id, driver_id, team_id, car_number, grid, position, is_classified,"
            " status, points, time_ms, laps_completed, fastest_lap_rank, is_final",
        ),
        (
            "laps",
            0x17,
            f"'{_id(0x16)}', 12, null, 91234, false",
            "session_entry_id, lap_number, position, lap_time_ms, is_deleted",
        ),
        (
            "pit_stops",
            0x18,
            f"'{_id(0x16)}', 20, 1, 22340, '14:31:07'",
            "session_entry_id, lap_number, stop_number, duration_ms, local_time",
        ),
        (
            "reference_driver_standings",
            0x19,
            f"'{_id(0x10)}', '{_id(0x14)}', '{_id(0x13)}', 25.00, 1, 1",
            "season_id, round_id, driver_id, points, position, wins",
        ),
        (
            "reference_team_standings",
            0x1A,
            f"'{_id(0x10)}', '{_id(0x14)}', '{_id(0x12)}', 40.50, null, 0",
            "season_id, round_id, team_id, points, position, wins",
        ),
        (
            "stints",
            0x1B,
            f"'{_id(0x16)}', 1, 'SOFT', 1, null, 3",
            "session_entry_id, stint_number, compound, lap_start, lap_end, tyre_age_at_start",
        ),
        (
            "race_control_messages",
            0x1C,
            f"'{_id(0x15)}', '2031-03-16T13:20:05Z', 'SafetyCar', 'SAFETY CAR DEPLOYED',"
            " null, null, null, null, 7",
            "session_id, recorded_at, category, message, flag, scope, sector, driver_number,"
            " lap_number",
        ),
        (
            "weather_samples",
            0x1D,
            f"'{_id(0x15)}', '2031-03-16T13:21:00.5Z', 25.8, 35.10, 48, 1011.2, false, 211, 2.6",
            "session_id, recorded_at, air_temperature_c, track_temperature_c, humidity_pct,"
            " pressure_mbar, rainfall, wind_direction_deg, wind_speed_mps",
        ),
    ]
    for table, n, vals, cols in statements:
        pg.execute(
            f"insert into f1.{table} ({base}, {cols}) values ('{_id(n)}', '{table}-{n}', {stamp},"
            f" {vals})"
        )


WEEKEND_TABLES = [
    "seasons",
    "circuits",
    "teams",
    "drivers",
    "rounds",
    "sessions",
    "session_entries",
    "laps",
    "pit_stops",
    "reference_driver_standings",
    "reference_team_standings",
    "stints",
    "race_control_messages",
    "weather_samples",
]
WEEKEND_IDS = set(range(0x10, 0x1E))


@pytest.fixture(scope="module")
def weekend(pg: Pg, collect: Collect) -> dict[str, Message]:
    """Create events for one synthetic row per table and return them by table name."""
    _insert_race_weekend(pg)
    wanted = {_id(n) for n in WEEKEND_IDS}

    def done(got: list[Message]) -> bool:
        return len({m.key["id"] for m in got if m.key["id"] in wanted}) == len(wanted)

    messages = collect([f"vane.f1.{t}" for t in WEEKEND_TABLES], done)
    return {m.topic.removeprefix("vane.f1."): m for m in messages if m.key["id"] in wanted}


def test_every_table_streams_to_its_default_topic(weekend: dict[str, Message]) -> None:
    assert set(weekend) == set(WEEKEND_TABLES)
    for table, message in weekend.items():
        assert message.value is not None
        assert message.value["op"] == "c"
        assert message.value["source"]["schema"] == "f1"
        assert message.value["source"]["table"] == table
        _save(f"{table}.c", message)


def test_date_is_epoch_days(weekend: dict[str, Message]) -> None:
    after = _after(weekend, "drivers")
    assert after["date_of_birth"] == (date(1985, 3, 14) - EPOCH).days
    race_date = _after(weekend, "rounds")["race_date"]
    assert race_date == (date(2031, 3, 16) - EPOCH).days


def test_timestamptz_is_iso_8601_utc_string(weekend: dict[str, Message]) -> None:
    after = _after(weekend, "sessions")
    assert after["starts_at"] == "2031-03-16T13:00:00.000000Z"
    assert TIMESTAMPTZ.match(after["created_at"])


def test_numeric_is_exact_decimal_string(weekend: dict[str, Message]) -> None:
    after = _after(weekend, "session_entries")
    assert after["points"] == "12.50"
    standings = _after(weekend, "reference_driver_standings")
    assert standings["points"] == "25.00"


def test_uuid_bool_integers_and_nulls(weekend: dict[str, Message]) -> None:
    after = _after(weekend, "session_entries")
    assert uuid.UUID(after["id"]) == uuid.UUID(int=0x16)
    assert after["is_classified"] is True
    assert after["is_final"] is False
    assert after["time_ms"] == 5400123
    assert after["position"] is None
    assert after["status"] == "finished"
