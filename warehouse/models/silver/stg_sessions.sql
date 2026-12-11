with bronze as (

    select * from {{ latest_row(bronze('sessions')) }}

),

typed as (

    select
        cast(id as uuid) as id,
        source_ref,
        created_at,
        updated_at,
        cast(round_id as uuid) as round_id,
        type,
        number,
        starts_at,
        scheduled_laps,
        status,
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
    round_id,
    type,
    number,
    starts_at,
    scheduled_laps,
    status,
    is_deleted,
    _lsn,
    _ingested_at
from typed
