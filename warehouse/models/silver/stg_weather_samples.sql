with bronze as (

    select * from {{ latest_row(bronze('weather_samples')) }}

),

typed as (

    select
        cast(id as uuid) as id,
        source_ref,
        created_at,
        updated_at,
        cast(session_id as uuid) as session_id,
        recorded_at,
        air_temperature_c,
        track_temperature_c,
        humidity_pct,
        pressure_mbar,
        rainfall,
        wind_direction_deg,
        wind_speed_mps,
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
    session_id,
    recorded_at,
    air_temperature_c,
    track_temperature_c,
    humidity_pct,
    pressure_mbar,
    rainfall,
    wind_direction_deg,
    wind_speed_mps,
    is_deleted,
    _lsn,
    _ingested_at
from typed
