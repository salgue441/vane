with results as (

    select
        result_id,
        race_id,
        session_id,
        session_type,
        is_sprint,
        season_year,
        round_number,
        race_name,
        driver_id,
        driver_name,
        team_id,
        team_name
    from {{ ref('mart_race_results') }}

),

laps as (

    select
        session_entry_id,
        lap_number,
        lap_time_ms,
        is_lap_deleted
    from {{ ref('stg_laps') }}
    where not is_deleted

),

clean_laps as (

    select
        result_id,
        lap_time_ms
    from {{ ref('int_clean_laps') }}
    where is_clean

),

clean_summary as (

    select
        result_id,
        count(*) as clean_lap_count,
        round(median(lap_time_ms))::bigint as race_pace_ms,
        case
            when count(*) >= 5
                then round(quantile_cont(lap_time_ms, 0.75) - quantile_cont(lap_time_ms, 0.25))::bigint
        end as consistency_ms
    from clean_laps
    group by result_id

),

entry_summary as (

    select
        session_entry_id as result_id,
        count(*) as total_laps,
        min(lap_time_ms) filter (where lap_time_ms > 0 and not is_lap_deleted) as fastest_lap_ms
    from laps
    group by session_entry_id

)

select
    results.result_id,
    results.race_id,
    results.session_id,
    results.session_type,
    results.is_sprint,
    results.season_year,
    results.round_number,
    results.race_name,
    results.driver_id,
    results.driver_name,
    results.team_id,
    results.team_name,
    entry_summary.total_laps,
    entry_summary.fastest_lap_ms,
    coalesce(clean_summary.clean_lap_count, 0) as clean_lap_count,
    clean_summary.race_pace_ms,
    clean_summary.consistency_ms
from entry_summary
inner join results on entry_summary.result_id = results.result_id
left join clean_summary on entry_summary.result_id = clean_summary.result_id
