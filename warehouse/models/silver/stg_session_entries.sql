with bronze as (

    select * from {{ latest_row(bronze('session_entries')) }}

),

typed as (

    select
        cast(id as uuid) as id,
        source_ref,
        created_at,
        updated_at,
        cast(session_id as uuid) as session_id,
        cast(driver_id as uuid) as driver_id,
        cast(team_id as uuid) as team_id,
        car_number,
        grid,
        position,
        is_classified,
        status,
        points,
        time_ms,
        laps_completed,
        fastest_lap_rank,
        is_final,
        _op = 'd' as is_deleted,
        _lsn,
        _ingested_at
    from bronze

)

select
    id,
    source_ref,
    created_at,
    updated_at,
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
    is_final,
    is_deleted,
    _lsn,
    _ingested_at
from typed
