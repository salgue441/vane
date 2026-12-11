with results as (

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

stints as (

    select
        id as stint_id,
        session_entry_id,
        stint_number,
        compound,
        tyre_age_at_start,
        lap_start,
        lap_end
    from {{ ref('stg_stints') }}
    where not is_deleted

),

lap_counts as (

    select
        stints.stint_id,
        count(*) as lap_count
    from stints
    inner join {{ ref('stg_laps') }} as laps
        on
            stints.session_entry_id = laps.session_entry_id
            and stints.lap_start <= laps.lap_number
            and coalesce(stints.lap_end >= laps.lap_number, true)
    where not laps.is_deleted
    group by stints.stint_id

),

pace as (

    select
        stints.stint_id,
        count(*) as clean_lap_count,
        round(median(laps.lap_time_ms))::bigint as median_lap_ms,
        case
            when count(*) >= 5 then round(regr_slope(laps.lap_time_ms, laps.lap_number), 1)
        end as degradation_ms_per_lap
    from stints
    inner join {{ ref('int_clean_laps') }} as laps
        on
            stints.session_entry_id = laps.result_id
            and stints.lap_start <= laps.lap_number
            and coalesce(stints.lap_end >= laps.lap_number, true)
    where laps.is_clean
    group by stints.stint_id

)

select
    stints.stint_id,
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
    stints.stint_number,
    stints.compound,
    stints.tyre_age_at_start,
    stints.lap_start,
    stints.lap_end,
    coalesce(lap_counts.lap_count, 0) as lap_count,
    coalesce(pace.clean_lap_count, 0) as clean_lap_count,
    pace.median_lap_ms,
    pace.degradation_ms_per_lap
from stints
inner join results on stints.session_entry_id = results.result_id
left join lap_counts on stints.stint_id = lap_counts.stint_id
left join pace on stints.stint_id = pace.stint_id
