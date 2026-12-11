-- Delivery is at least once: one sample per driver and moment.
with samples as (

    select * from {{ bronze('telemetry_car') }}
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
    lap_number,
    speed_kph,
    rpm,
    gear,
    throttle_pct,
    brake_pct,
    drs,
    _ingested_at
from samples
