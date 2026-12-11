with bronze as (

    select * from {{ latest_row(bronze('seasons')) }}

),

typed as (

    select
        cast(id as uuid) as id,
        source_ref,
        created_at,
        updated_at,
        year,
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
    year,
    is_deleted,
    _lsn,
    _ingested_at
from typed
