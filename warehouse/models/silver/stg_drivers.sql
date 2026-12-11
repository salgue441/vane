with bronze as (

    select * from {{ latest_row(bronze('drivers')) }}

),

typed as (

    select
        cast(id as uuid) as id,
        source_ref,
        created_at,
        updated_at,
        reference,
        forename,
        surname,
        abbreviation,
        nationality,
        permanent_number,
        date_of_birth,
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
    forename,
    surname,
    abbreviation,
    nationality,
    permanent_number,
    date_of_birth,
    is_deleted,
    _lsn,
    _ingested_at
from typed
