with knockout as (

    {{ knockout_qualifying(['Q1', 'Q2', 'Q3']) }}

),

aggregate_sessions as (

    select
        sessions.round_id as race_id,
        sessions.id as session_id,
        entries.driver_id,
        entries.team_id,
        min(laps.lap_time_ms) as best_ms
    from {{ ref('stg_sessions') }} as sessions
    inner join {{ ref('stg_session_entries') }} as entries
        on sessions.id = entries.session_id
    left join {{ ref('stg_laps') }} as laps
        on
            entries.id = laps.session_entry_id
            and not laps.is_deleted
            and not laps.is_lap_deleted
            and laps.lap_time_ms > 0
    where
        sessions.type = 'QA'
        and not sessions.is_deleted
        and not entries.is_deleted
        and sessions.round_id not in (select knockout.race_id from knockout)
    group by sessions.round_id, sessions.id, entries.driver_id, entries.team_id

),

aggregate_totals as (

    select
        race_id,
        driver_id,
        any_value(team_id) as team_id,
        min(best_ms) as best_time_ms,
        count(best_ms) as timed_sessions,
        sum(best_ms) as total_ms
    from aggregate_sessions
    group by race_id, driver_id

),

aggregate_rounds as (

    select
        race_id,
        count(distinct session_id) as sessions_in_round
    from aggregate_sessions
    group by race_id

),

aggregated as (

    select
        totals.race_id,
        totals.driver_id,
        totals.team_id,
        totals.best_time_ms,
        totals.timed_sessions = rounds.sessions_in_round as is_complete,
        case
            when totals.timed_sessions = rounds.sessions_in_round then totals.total_ms
        end as complete_total_ms
    from aggregate_totals as totals
    inner join aggregate_rounds as rounds on totals.race_id = rounds.race_id

),

aggregate_ranked as (

    select
        race_id,
        driver_id,
        team_id,
        best_time_ms,
        case
            when is_complete then rank() over (partition by race_id order by complete_total_ms)
        end as classification_position
    from aggregated

),

single_session as (

    select
        sessions.round_id as race_id,
        entries.driver_id,
        entries.team_id,
        min(laps.lap_time_ms) as best_time_ms,
        min(entries.position) as classification_position
    from {{ ref('stg_sessions') }} as sessions
    inner join {{ ref('stg_session_entries') }} as entries
        on sessions.id = entries.session_id
    left join {{ ref('stg_laps') }} as laps
        on
            entries.id = laps.session_entry_id
            and not laps.is_deleted
            and not laps.is_lap_deleted
            and laps.lap_time_ms > 0
    where
        sessions.type = 'QB'
        and not sessions.is_deleted
        and not entries.is_deleted
        and sessions.round_id not in (select knockout.race_id from knockout)
        and sessions.round_id not in (select aggregate_sessions.race_id from aggregate_sessions)
    group by sessions.round_id, entries.driver_id, entries.team_id

),

qualifying as (

    select
        race_id,
        driver_id,
        team_id,
        'knockout' as qualifying_format,
        segment_1_best_ms as q1_best_ms,
        segment_2_best_ms as q2_best_ms,
        segment_3_best_ms as q3_best_ms,
        best_time_ms,
        classification_position
    from knockout

    union all

    select
        race_id,
        driver_id,
        team_id,
        'aggregate' as qualifying_format,
        null as q1_best_ms,
        null as q2_best_ms,
        null as q3_best_ms,
        best_time_ms,
        classification_position
    from aggregate_ranked

    union all

    select
        race_id,
        driver_id,
        team_id,
        'single_session' as qualifying_format,
        null as q1_best_ms,
        null as q2_best_ms,
        null as q3_best_ms,
        best_time_ms,
        classification_position
    from single_session

),

race_grid as (

    select
        race_id,
        driver_id,
        min(grid_position) as grid_position
    from {{ ref('mart_race_results') }}
    where session_type = 'R'
    group by race_id, driver_id

)

select
    qualifying.race_id,
    races.season_year,
    races.round_number,
    races.race_name,
    races.race_date,
    qualifying.driver_id,
    drivers.full_name as driver_name,
    drivers.driver_code,
    qualifying.team_id,
    teams.team_name,
    qualifying.qualifying_format,
    qualifying.q1_best_ms,
    qualifying.q2_best_ms,
    qualifying.q3_best_ms,
    qualifying.best_time_ms,
    qualifying.classification_position,
    coalesce(qualifying.classification_position = 1, false) as is_pole,
    race_grid.grid_position as race_grid_position
from qualifying
inner join {{ ref('dim_races') }} as races on qualifying.race_id = races.race_id
inner join {{ ref('dim_drivers') }} as drivers on qualifying.driver_id = drivers.driver_id
inner join {{ ref('dim_teams') }} as teams on qualifying.team_id = teams.team_id
left join race_grid
    on qualifying.race_id = race_grid.race_id and qualifying.driver_id = race_grid.driver_id
