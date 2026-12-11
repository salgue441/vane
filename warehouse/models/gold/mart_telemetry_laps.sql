with laps as (

    select
        session_id,
        driver_id,
        lap_number,
        count(*) as sample_count,
        max(speed_kph) as top_speed_kph,
        round(avg(speed_kph), 1) as avg_speed_kph,
        max(rpm) as max_rpm,
        round(avg(least(throttle_pct, 100)), 1) as avg_throttle_pct,
        round(avg((throttle_pct >= 99)::int), 3) as full_throttle_share,
        round(avg((brake_pct > 0)::int), 3) as braking_share,
        round(avg((drs in (10, 12, 14))::int), 3) as drs_open_share
    from {{ ref('stg_telemetry_car') }}
    where lap_number is not null
    group by session_id, driver_id, lap_number

),

results as (

    select
        result_id,
        race_id,
        session_id,
        session_type,
        season_year,
        round_number,
        race_name,
        driver_id,
        driver_name,
        team_id,
        team_name
    from {{ ref('mart_race_results') }}

),

timed as (

    select
        result_id,
        lap_number,
        lap_time_ms,
        is_clean
    from {{ ref('int_clean_laps') }}

)

select
    results.result_id,
    results.race_id,
    results.session_id,
    results.session_type,
    results.season_year,
    results.round_number,
    results.race_name,
    results.driver_id,
    results.driver_name,
    results.team_id,
    results.team_name,
    laps.lap_number,
    timed.lap_time_ms,
    coalesce(timed.is_clean, false) as is_clean_lap,
    laps.sample_count,
    laps.top_speed_kph,
    laps.avg_speed_kph,
    laps.max_rpm,
    laps.avg_throttle_pct,
    laps.full_throttle_share,
    laps.braking_share,
    laps.drs_open_share
from laps
inner join results
    on
        laps.session_id = results.session_id
        and laps.driver_id = results.driver_id
left join timed
    on
        results.result_id = timed.result_id
        and laps.lap_number = timed.lap_number
