from pathlib import Path

import duckdb

from vane_runner.adapters.duckdb_laps import DuckDbLapFeatures

_SCHEMA = """
create schema silver;
create table silver.stg_seasons (id integer, year integer, is_deleted boolean);
create table silver.stg_rounds (id integer, season_id integer, number integer, is_deleted boolean);
create table silver.stg_sessions
    (id varchar, round_id integer, type varchar, starts_at timestamp, is_deleted boolean);
create table silver.stg_session_entries (id integer, session_id varchar, is_deleted boolean);
create table silver.stg_laps
    (session_entry_id integer, lap_number integer, lap_time_ms bigint,
     is_lap_deleted boolean, is_deleted boolean);
insert into silver.stg_seasons values (1, 2024, false);
insert into silver.stg_rounds values (1, 1, 1, false), (2, 1, 2, false);
insert into silver.stg_sessions values
    ('old', 1, 'R', '2024-03-01', false),
    ('new', 2, 'SR', '2024-04-01', false),
    ('quali', 2, 'Q1', '2024-04-02', false);
insert into silver.stg_session_entries values
    (1, 'old', false), (2, 'new', false), (3, 'new', false), (4, 'quali', false);
insert into silver.stg_laps values
    (1, 2, 90000, false, false),
    (2, 1, 150000, false, false),
    (2, 2, 100000, false, false),
    (2, 3, 100000, false, false),
    (3, 2, 200000, false, false),
    (3, 3, null, false, false),
    (3, 4, 1, true, false),
    (3, 5, 1, false, true),
    (4, 2, 90000, false, false);
"""


def database(path: Path) -> Path:
    with duckdb.connect(str(path)) as connection:
        connection.execute(_SCHEMA)
    return path


def test_laps_are_relative_to_the_session_and_the_driver(tmp_path: Path) -> None:
    reader = DuckDbLapFeatures(database(tmp_path / "work.duckdb"))

    newest, oldest = reader.sessions(10)

    assert (newest.session_id, newest.season_year, newest.round_number) == ("new", 2024, 2)
    assert newest.session_type == "SR"
    # First laps, laps without a time, deleted laps and deleted rows are left out.
    assert sorted(newest.features) == [(1.0, 1.0), (1.0, 1.0), (2.0, 1.0)]
    assert oldest.session_id == "old"


def test_only_the_most_recent_race_sessions_are_read(tmp_path: Path) -> None:
    reader = DuckDbLapFeatures(database(tmp_path / "work.duckdb"))

    assert [s.session_id for s in reader.sessions(1)] == ["new"]
