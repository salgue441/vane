with bronze as (

    select * from {{ latest_row(bronze('circuits')) }}

),

typed as (

    select
        cast(id as uuid) as id,
        source_ref,
        created_at,
        updated_at,
        reference,
        name,
        locality,
        country,
        country_code,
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
    locality,
    country,
    country_code,
    is_deleted,
    _lsn,
    _ingested_at
from typed
