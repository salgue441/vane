-- Operational schema for the Formula 1 source of truth.
-- Every table carries the same four bookkeeping columns and replicates full
-- row images, so downstream consumers always see complete before/after rows.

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
    session_id uuid not null references f1.sessions (id),
    driver_id uuid not null references f1.drivers (id),
    team_id uuid not null references f1.teams (id),
    car_number int,
    grid int,
    position int,
    is_classified boolean,
    status text check (status in (
        'finished', 'lapped', 'accident', 'retired', 'disqualified',
        'did_not_start', 'did_not_qualify', 'did_not_prequalify'
    )),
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
    is_deleted boolean not null,
    unique (session_entry_id, lap_number)
);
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
