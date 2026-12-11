with bronze as (

    select * from {{ latest_row(bronze('stints')) }}

),

typed as (

    select
        cast(id as uuid) as id,
        source_ref,
        created_at,
        updated_at,
        cast(session_entry_id as uuid) as session_entry_id,
        stint_number,
        compound,
        lap_start,
        lap_end,
        tyre_age_at_start,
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
    stint_number,
    compound,
    lap_start,
    lap_end,
    tyre_age_at_start,
    is_deleted,
    _lsn,
    _ingested_at
from typed
