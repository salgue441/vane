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

timed_laps as (

    select
        results.result_id,
        results.session_id,
        laps.lap_number,
        laps.lap_time_ms
    from laps
    inner join results on laps.session_entry_id = results.result_id
    where laps.lap_time_ms > 0 and not laps.is_lap_deleted

),

field_lap_medians as (

    select
        session_id,
        lap_number,
        median(lap_time_ms) as field_median_ms
    from timed_laps
    where lap_number > 1
    group by session_id, lap_number

),

typical_laps as (

    select
        session_id,
        median(field_median_ms) as typical_ms
    from field_lap_medians
    group by session_id

),

neutralised_laps as (

    select
        field_lap_medians.session_id,
        field_lap_medians.lap_number
    from field_lap_medians
    inner join typical_laps on field_lap_medians.session_id = typical_laps.session_id
    where field_lap_medians.field_median_ms > {{ var('neutralised_lap_ratio') }} * typical_laps.typical_ms

),

pit_laps as (

    select
        session_entry_id,
        lap_number
    from {{ ref('stg_pit_stops') }}
    where not is_deleted and lap_number is not null

    union

    select
        session_entry_id,
        lap_number + 1 as lap_number
    from {{ ref('stg_pit_stops') }}
    where not is_deleted and lap_number is not null

),

candidate_laps as (

    select
        timed_laps.result_id,
        timed_laps.lap_time_ms
    from timed_laps
    left join pit_laps
        on
            timed_laps.result_id = pit_laps.session_entry_id
            and timed_laps.lap_number = pit_laps.lap_number
    left join neutralised_laps
        on
            timed_laps.session_id = neutralised_laps.session_id
            and timed_laps.lap_number = neutralised_laps.lap_number
    where
        timed_laps.lap_number > 1
        and pit_laps.lap_number is null
        and neutralised_laps.lap_number is null

),

driver_medians as (

    select
        result_id,
        median(lap_time_ms) as driver_median_ms
    from candidate_laps
    group by result_id

),

clean_laps as (

    select
        candidate_laps.result_id,
        candidate_laps.lap_time_ms
    from candidate_laps
    inner join driver_medians on candidate_laps.result_id = driver_medians.result_id
    where candidate_laps.lap_time_ms <= {{ var('slow_lap_ratio') }} * driver_medians.driver_median_ms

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
