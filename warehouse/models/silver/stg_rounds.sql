with bronze as (

    select * from {{ latest_row(bronze('rounds')) }}

),

typed as (

    select
        cast(id as uuid) as id,
        source_ref,
        created_at,
        updated_at,
        cast(season_id as uuid) as season_id,
        cast(circuit_id as uuid) as circuit_id,
        number,
        name,
        race_date,
        is_cancelled,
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
    season_id,
    circuit_id,
    number,
    name,
    race_date,
    is_cancelled,
    is_deleted,
    _lsn,
    _ingested_at
from typed
