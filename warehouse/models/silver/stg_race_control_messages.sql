with bronze as (

    select * from {{ latest_row(bronze('race_control_messages')) }}

),

typed as (

    select
        cast(id as uuid) as id,
        source_ref,
        created_at,
        updated_at,
        cast(session_id as uuid) as session_id,
        recorded_at,
        category,
        message,
        flag,
        scope,
        sector,
        driver_number,
        lap_number,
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
    recorded_at,
    category,
    message,
    flag,
    scope,
    sector,
    driver_number,
    lap_number,
    is_deleted,
    _lsn,
    _ingested_at
from typed
