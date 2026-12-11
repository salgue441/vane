"""Silver and Gold models fed by OpenF1, on the synthetic recording."""

from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from uuid import UUID

import pytest

from warehouse.tests_py.bronze import Event, build_events, write_bronze
from warehouse.tests_py.dbt_harness import DbtRun, query, run_dbt
from warehouse.tests_py.openf1_bronze import openf1_events
from warehouse.tests_py.paths import FIXTURE_DIR

pytestmark = pytest.mark.integration

RACE_LAPS = 56
SAMPLES_PER_LAP = 4

NEUTRALISED = """
    select lap_number from silver.int_clean_laps
    where session_type = '{session_type}' and is_neutralised
    group by lap_number order by lap_number
"""


def build(tmp_path: Path, events: list[Event]) -> DbtRun:
    write_bronze(tmp_path / "bronze", events)
    run = run_dbt(["build"], bronze_root=tmp_path / "bronze", workdir=tmp_path / "run")
    assert run.success, run.failures()
    return run


def neutralised(run: DbtRun, session_type: str = "R") -> list[int]:
    rows = query(run.database, NEUTRALISED.format(session_type=session_type))
    return [r[0] for r in rows]


@pytest.fixture(scope="module")
def recorded(tmp_path_factory: pytest.TempPathFactory) -> list[Event]:
    return openf1_events(tmp_path_factory.mktemp("openf1"))


@pytest.fixture(scope="module")
def telemetry_build(recorded: list[Event], tmp_path_factory: pytest.TempPathFactory) -> DbtRun:
    # Telemetry is delivered at least once: land some of it twice.
    again = [
        replace(e, lsn=e.lsn + 10_000_000) for e in recorded if e.table.startswith("telemetry")
    ]
    return build(tmp_path_factory.mktemp("telemetry"), build_events(FIXTURE_DIR) + recorded + again)


def test_each_stint_has_its_laps_and_compound(telemetry_build: DbtRun) -> None:
    rows = query(
        telemetry_build.database,
        "select driver_name, stint_number, compound, tyre_age_at_start, lap_start, lap_end, "
        "lap_count, clean_lap_count, degradation_ms_per_lap "
        "from gold.mart_stints order by driver_name, stint_number",
    )
    assert [r[:7] for r in rows] == [
        ("Lando Norris", 1, "MEDIUM", 0, 1, 5, 5),
        ("Max Verstappen", 1, "SOFT", 3, 1, 2, 2),
        ("Max Verstappen", 2, "HARD", 0, 3, 5, 3),
    ]
    # Of laps 1-5, the first is never clean and 3 and 4 ran behind the safety car.
    assert [r[7] for r in rows] == [2, 1, 1]
    assert [r[8] for r in rows] == [None, None, None]


def test_race_control_decides_which_laps_were_neutralised(
    telemetry_build: DbtRun, fixture_build: DbtRun
) -> None:
    assert neutralised(telemetry_build) == [3, 4]
    # Without race control data the lap times decide, as for the sprint here.
    assert neutralised(telemetry_build, "SR") == neutralised(fixture_build, "SR")
    assert neutralised(fixture_build) != [3, 4]


def _message(template: Event, lsn: int, **values: object) -> Event:
    changed = {**template.values, "id": UUID(int=lsn), "driver_number": None, **values}
    return replace(template, values=changed, lsn=lsn)


def test_a_red_flag_and_a_safety_car_that_never_comes_in(
    recorded: list[Event], tmp_path: Path
) -> None:
    template = next(e for e in recorded if e.table == "race_control_messages")
    later = template.values["recorded_at"] + timedelta(hours=1)
    messages = [
        _message(
            template,
            9_000_001,
            recorded_at=later,
            category="Flag",
            flag="RED",
            message="RED FLAG",
            lap_number=20,
        ),
        _message(
            template,
            9_000_002,
            recorded_at=later + timedelta(minutes=30),
            category="SafetyCar",
            flag=None,
            message="VIRTUAL SAFETY CAR DEPLOYED",
            lap_number=54,
        ),
    ]

    run = build(tmp_path, build_events(FIXTURE_DIR) + messages)

    assert neutralised(run) == [20, 21, 54, 55, RACE_LAPS]


def test_each_lap_of_telemetry_is_summarised_once(telemetry_build: DbtRun) -> None:
    rows = query(
        telemetry_build.database,
        "select driver_name, lap_number, sample_count, top_speed_kph, drs_open_share, "
        "lap_time_ms is not null from gold.mart_telemetry_laps order by driver_name, lap_number",
    )
    # Car 99 has no entry in the session, so none of its samples were published.
    assert [(r[0], r[1]) for r in rows] == [
        (driver, lap) for driver in ("Lando Norris", "Max Verstappen") for lap in range(1, 6)
    ]
    assert {r[2] for r in rows} == {SAMPLES_PER_LAP}
    assert all(250 <= r[3] <= 400 for r in rows)
    assert all(0 <= r[4] <= 1 for r in rows)
    assert all(r[5] for r in rows)


def test_positions_and_weather_are_available_in_silver(
    telemetry_build: DbtRun, recorded: list[Event]
) -> None:
    for table in ("telemetry_position", "weather_samples", "race_control_messages"):
        want = sum(1 for e in recorded if e.table == table)
        got = query(telemetry_build.database, f"select count(*) from silver.stg_{table}")
        assert got[0][0] == want > 0, table


@pytest.mark.parametrize("model", ["mart_stints", "mart_telemetry_laps"])
def test_without_openf1_data_the_marts_are_empty(fixture_build: DbtRun, model: str) -> None:
    assert query(fixture_build.database, f"select count(*) from gold.{model}") == [(0,)]
