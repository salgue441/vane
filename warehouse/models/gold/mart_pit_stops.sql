with race_entries as (

    select
        result_id,
        race_id,
        season_year,
        round_number,
        race_name,
        team_id,
        team_name
    from {{ ref('mart_race_results') }}
    where session_type = 'R'

),

stops as (

    select
        session_entry_id,
        duration_ms
    from {{ ref('stg_pit_stops') }}
    where not is_deleted

)

select
    race_entries.race_id,
    race_entries.season_year,
    race_entries.round_number,
    race_entries.race_name,
    race_entries.team_id,
    race_entries.team_name,
    count(*) as stop_count,
    count(stops.duration_ms) as timed_stop_count,
    round(median(stops.duration_ms))::bigint as median_duration_ms,
    min(stops.duration_ms) as fastest_duration_ms,
    count(*) filter (where stops.duration_ms > {{ var('long_stop_threshold_ms') }}) as long_stop_count
from stops
inner join race_entries on stops.session_entry_id = race_entries.result_id
group by
    race_entries.race_id,
    race_entries.season_year,
    race_entries.round_number,
    race_entries.race_name,
    race_entries.team_id,
    race_entries.team_name
