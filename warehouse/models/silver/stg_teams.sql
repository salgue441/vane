with bronze as (

    select * from {{ latest_row(bronze('teams')) }}

),

typed as (

    select
        cast(id as uuid) as id,
        source_ref,
        created_at,
        updated_at,
        reference,
        name,
        nationality,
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
    reference,
    name,
    nationality,
    is_deleted,
    _lsn,
    _ingested_at
from typed
