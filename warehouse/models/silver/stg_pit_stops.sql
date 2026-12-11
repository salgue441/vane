with bronze as (

    select * from {{ latest_row(bronze('pit_stops')) }}

),

typed as (

    select
        cast(id as uuid) as id,
        source_ref,
        created_at,
        updated_at,
        cast(session_entry_id as uuid) as session_entry_id,
        lap_number,
        stop_number,
        duration_ms,
        local_time,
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
    session_entry_id,
    lap_number,
    stop_number,
    duration_ms,
    local_time,
    is_deleted,
    _lsn,
    _ingested_at
from typed
