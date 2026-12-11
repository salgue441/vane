{{ config(materialized='view') }}

-- A view: nothing in Gold reads positions, so a build does not scan them.
with samples as (

    select * from {{ bronze('telemetry_position') }}
    qualify
        row_number() over (
            partition by session_id, driver_id, recorded_at
            order by _lsn desc, _ingested_at desc
        ) = 1

)

select
    cast(session_id as uuid) as session_id,
    cast(driver_id as uuid) as driver_id,
    recorded_at,
    x,
    y,
    z,
    _ingested_at
from samples
