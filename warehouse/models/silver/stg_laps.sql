with bronze as (

    select * from {{ latest_row(bronze('laps')) }}

),

typed as (

    select
        cast(id as uuid) as id,
        source_ref,
        created_at,
        updated_at,
        cast(session_entry_id as uuid) as session_entry_id,
        lap_number,
        position,
        lap_time_ms,
        is_deleted as is_lap_deleted,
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
    position,
    lap_time_ms,
    is_lap_deleted,
    is_deleted,
    _lsn,
    _ingested_at
from typed
