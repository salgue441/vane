-- Operational schema for the Formula 1 source of truth.
-- Every table carries the same four bookkeeping columns and replicates full
-- row images, so downstream consumers always see complete before/after rows.
--
-- This is the source system, and source systems hold dirty data. A few rules
-- are deliberately not enforced here, so that bad rows reach change data
-- capture and are caught by the data contracts instead:
--   * session_entries.session_id and driver_id may be null;
--   * session_entries.status is not limited to the known vocabulary;
--   * laps may repeat a (session_entry_id, lap_number).
-- Keys, foreign keys and everything the replayer's idempotence rests on stay.

create schema f1;

create function f1.touch_updated_at() returns trigger
    language plpgsql as $$
begin
    new.updated_at = now();
    return new;
end;
$$;

create table f1.circuits (
    id uuid primary key,
    source_ref text not null unique,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    reference text not null,
    name text not null,
    locality text,
    country text,
    country_code text
);
alter table f1.circuits replica identity full;
create trigger circuits_touch_updated_at before update on f1.circuits
    for each row execute function f1.touch_updated_at();

create table f1.drivers (
    id uuid primary key,
    source_ref text not null unique,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    reference text not null,
    forename text not null,
    surname text not null,
    abbreviation text,
    nationality text,
    permanent_number int,
    date_of_birth date
);
alter table f1.drivers replica identity full;
create trigger drivers_touch_updated_at before update on f1.drivers
    for each row execute function f1.touch_updated_at();

create table f1.teams (
    id uuid primary key,
    source_ref text not null unique,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    reference text not null,
    name text not null,
    nationality text
);
alter table f1.teams replica identity full;
create trigger teams_touch_updated_at before update on f1.teams
    for each row execute function f1.touch_updated_at();

create table f1.seasons (
    id uuid primary key,
    source_ref text not null unique,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    year int not null unique
);
alter table f1.seasons replica identity full;
create trigger seasons_touch_updated_at before update on f1.seasons
    for each row execute function f1.touch_updated_at();

create table f1.rounds (
    id uuid primary key,
    source_ref text not null unique,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    season_id uuid not null references f1.seasons (id),
    circuit_id uuid not null references f1.circuits (id),
    number int not null,
    name text not null,
    race_date date,
    is_cancelled boolean not null
);
alter table f1.rounds replica identity full;
create trigger rounds_touch_updated_at before update on f1.rounds
    for each row execute function f1.touch_updated_at();

create table f1.sessions (
    id uuid primary key,
    source_ref text not null unique,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    round_id uuid not null references f1.rounds (id),
    type text not null check (type in (
        'R', 'SR', 'Q1', 'Q2', 'Q3', 'QB', 'QA', 'QO',
        'SQ1', 'SQ2', 'SQ3', 'FP1', 'FP2', 'FP3'
    )),
    number int not null,
    starts_at timestamptz,
    scheduled_laps int,
    status text not null check (status in ('scheduled', 'live', 'finished'))
);
alter table f1.sessions replica identity full;
create trigger sessions_touch_updated_at before update on f1.sessions
    for each row execute function f1.touch_updated_at();

create table f1.session_entries (
    id uuid primary key,
    source_ref text not null unique,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    session_id uuid references f1.sessions (id),
    driver_id uuid references f1.drivers (id),
    team_id uuid not null references f1.teams (id),
    car_number int,
    grid int,
    position int,
    is_classified boolean,
    status text,
    points numeric(6, 2),
    time_ms bigint,
    laps_completed int,
    fastest_lap_rank int,
    is_final boolean not null default false
);
alter table f1.session_entries replica identity full;
create trigger session_entries_touch_updated_at before update on f1.session_entries
    for each row execute function f1.touch_updated_at();

create table f1.laps (
    id uuid primary key,
    source_ref text not null unique,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    session_entry_id uuid not null references f1.session_entries (id),
    lap_number int not null,
    position int,
    lap_time_ms bigint,
    is_deleted boolean not null
);
create index laps_entry_lap_number on f1.laps (session_entry_id, lap_number);
alter table f1.laps replica identity full;
create trigger laps_touch_updated_at before update on f1.laps
    for each row execute function f1.touch_updated_at();

create table f1.pit_stops (
    id uuid primary key,
    source_ref text not null unique,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    session_entry_id uuid not null references f1.session_entries (id),
    lap_number int,
    stop_number int not null,
    duration_ms bigint,
    local_time text,
    unique (session_entry_id, stop_number)
);
alter table f1.pit_stops replica identity full;
create trigger pit_stops_touch_updated_at before update on f1.pit_stops
    for each row execute function f1.touch_updated_at();

create table f1.reference_driver_standings (
    id uuid primary key,
    source_ref text not null unique,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    season_id uuid not null references f1.seasons (id),
    round_id uuid not null references f1.rounds (id),
    driver_id uuid not null references f1.drivers (id),
    points numeric(7, 2) not null,
    position int,
    wins int not null
);
alter table f1.reference_driver_standings replica identity full;
create trigger reference_driver_standings_touch_updated_at before update on f1.reference_driver_standings
    for each row execute function f1.touch_updated_at();

create table f1.reference_team_standings (
    id uuid primary key,
    source_ref text not null unique,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    season_id uuid not null references f1.seasons (id),
    round_id uuid not null references f1.rounds (id),
    team_id uuid not null references f1.teams (id),
    points numeric(7, 2) not null,
    position int,
    wins int not null
);
alter table f1.reference_team_standings replica identity full;
create trigger reference_team_standings_touch_updated_at before update on f1.reference_team_standings
    for each row execute function f1.touch_updated_at();

-- The three tables below exist only for sessions OpenF1 covers; they stay empty
-- when no telemetry has been fetched.

create table f1.stints (
    id uuid primary key,
    source_ref text not null unique,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    session_entry_id uuid not null references f1.session_entries (id),
    stint_number int not null,
    compound text,
    lap_start int not null,
    lap_end int,
    tyre_age_at_start int,
    unique (session_entry_id, stint_number)
);
alter table f1.stints replica identity full;
create trigger stints_touch_updated_at before update on f1.stints
    for each row execute function f1.touch_updated_at();

create table f1.race_control_messages (
    id uuid primary key,
    source_ref text not null unique,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    session_id uuid not null references f1.sessions (id),
    recorded_at timestamptz not null,
    category text not null,
    message text not null,
    flag text,
    scope text,
    sector int,
    driver_number int,
    lap_number int
);
alter table f1.race_control_messages replica identity full;
create trigger race_control_messages_touch_updated_at before update on f1.race_control_messages
    for each row execute function f1.touch_updated_at();

create table f1.weather_samples (
    id uuid primary key,
    source_ref text not null unique,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    session_id uuid not null references f1.sessions (id),
    recorded_at timestamptz not null,
    air_temperature_c numeric(7, 2),
    track_temperature_c numeric(7, 2),
    humidity_pct numeric(7, 2),
    pressure_mbar numeric(7, 2),
    rainfall boolean not null,
    wind_direction_deg int,
    wind_speed_mps numeric(7, 2)
);
alter table f1.weather_samples replica identity full;
create trigger weather_samples_touch_updated_at before update on f1.weather_samples
    for each row execute function f1.touch_updated_at();
