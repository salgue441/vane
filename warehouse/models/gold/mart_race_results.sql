with race_sessions as (

    select
        id,
        round_id,
        type
    from {{ ref('stg_sessions') }}
    where not is_deleted and type in ('R', 'SR')

),

entries as (

    select
        id,
        session_id,
        driver_id,
        team_id,
        car_number,
        grid,
        position,
        is_classified,
        status,
        points,
        time_ms,
        laps_completed,
        fastest_lap_rank,
        is_final
    from {{ ref('stg_session_entries') }}
    where not is_deleted

),

joined as (

    select
        entries.id as result_id,
        races.race_id,
        race_sessions.id as session_id,
        race_sessions.type as session_type,
        race_sessions.type = 'SR' as is_sprint,
        races.season_year,
        races.round_number,
        races.race_name,
        races.race_date,
        races.circuit_id,
        races.circuit_name,
        entries.driver_id,
        drivers.full_name as driver_name,
        drivers.driver_code,
        entries.team_id,
        teams.team_name,
        entries.car_number,
        entries.grid as grid_position,
        entries.position as finish_position,
        entries.status as result_status,
        entries.is_classified,
        entries.points,
        entries.laps_completed,
        entries.time_ms as race_time_ms,
        entries.fastest_lap_rank,
        entries.is_final
    from entries
    inner join race_sessions on entries.session_id = race_sessions.id
    inner join {{ ref('dim_races') }} as races on race_sessions.round_id = races.race_id
    inner join {{ ref('dim_drivers') }} as drivers on entries.driver_id = drivers.driver_id
    inner join {{ ref('dim_teams') }} as teams on entries.team_id = teams.team_id

)

select
    result_id,
    race_id,
    session_id,
    session_type,
    is_sprint,
    season_year,
    round_number,
    race_name,
    race_date,
    circuit_id,
    circuit_name,
    driver_id,
    driver_name,
    driver_code,
    team_id,
    team_name,
    car_number,
    grid_position,
    coalesce(grid_position = 0, false) as is_pit_lane_start,
    finish_position,
    case
        when grid_position > 0 then grid_position - finish_position
    end as positions_gained,
    result_status,
    is_classified,
    case
        when result_status in ('finished', 'lapped') then coalesce(not is_classified, false)
        when result_status is not null then true
        when is_classified is not null then not is_classified
    end as is_dnf,
    points,
    not is_sprint and coalesce(finish_position = 1, false) as is_win,
    not is_sprint and coalesce(finish_position between 1 and 3, false) as is_podium,
    laps_completed,
    race_time_ms,
    fastest_lap_rank,
    is_final
from joined
