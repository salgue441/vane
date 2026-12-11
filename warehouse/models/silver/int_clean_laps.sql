-- Every timed lap of a race or sprint, flagged as clean or not (see
-- mart_lap_pace for the rule).
with race_sessions as (

    select
        id,
        type
    from {{ ref('stg_sessions') }}
    where not is_deleted and type in ('R', 'SR')

),

timed_laps as (

    select
        entries.id as result_id,
        entries.session_id,
        race_sessions.type as session_type,
        laps.lap_number,
        laps.lap_time_ms
    from {{ ref('stg_laps') }} as laps
    inner join {{ ref('stg_session_entries') }} as entries on laps.session_entry_id = entries.id
    inner join race_sessions on entries.session_id = race_sessions.id
    where
        not laps.is_deleted
        and not entries.is_deleted
        and laps.lap_time_ms > 0
        and not laps.is_lap_deleted

),

messages as (

    select
        id,
        session_id,
        recorded_at,
        category,
        message,
        flag,
        lap_number
    from {{ ref('stg_race_control_messages') }}
    where not is_deleted

),

safety_car_starts as (

    select
        id,
        session_id,
        recorded_at,
        lap_number
    from messages
    where
        category = 'SafetyCar'
        and message like '%SAFETY CAR DEPLOYED%'
        and lap_number is not null

),

safety_car_ends as (

    select
        session_id,
        recorded_at,
        lap_number
    from messages
    where
        category = 'SafetyCar'
        and (message like '%SAFETY CAR IN THIS LAP%' or message like '%VIRTUAL SAFETY CAR ENDING%')
        and lap_number is not null

),

-- A safety car that has not been called in runs to the end of the data.
neutralised_periods as (

    select
        safety_car_starts.session_id,
        safety_car_starts.lap_number as first_lap,
        min(safety_car_ends.lap_number) as last_lap
    from safety_car_starts
    left join safety_car_ends
        on
            safety_car_starts.session_id = safety_car_ends.session_id
            and safety_car_starts.recorded_at < safety_car_ends.recorded_at
    group by safety_car_starts.id, safety_car_starts.session_id, safety_car_starts.lap_number

    union all

    -- A red flag spoils the lap it falls on and the lap that resumes.
    select
        session_id,
        lap_number as first_lap,
        lap_number + 1 as last_lap
    from messages
    where flag = 'RED' and lap_number is not null

),

controlled_sessions as (

    select distinct session_id from messages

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

    -- From race control where there is any ...
    select distinct
        field_lap_medians.session_id,
        field_lap_medians.lap_number
    from field_lap_medians
    inner join neutralised_periods
        on
            field_lap_medians.session_id = neutralised_periods.session_id
            and field_lap_medians.lap_number >= neutralised_periods.first_lap
            and (
                neutralised_periods.last_lap is null
                or field_lap_medians.lap_number <= neutralised_periods.last_lap
            )

    union all

    -- ... and otherwise inferred from the whole field slowing down.
    select
        field_lap_medians.session_id,
        field_lap_medians.lap_number
    from field_lap_medians
    inner join typical_laps on field_lap_medians.session_id = typical_laps.session_id
    where
        field_lap_medians.field_median_ms > {{ var('neutralised_lap_ratio') }} * typical_laps.typical_ms
        and field_lap_medians.session_id not in (select controlled_sessions.session_id from controlled_sessions)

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

flagged as (

    select
        timed_laps.result_id,
        timed_laps.session_id,
        timed_laps.session_type,
        timed_laps.lap_number,
        timed_laps.lap_time_ms,
        pit_laps.lap_number is not null as is_pit_lap,
        neutralised_laps.lap_number is not null as is_neutralised
    from timed_laps
    left join pit_laps
        on
            timed_laps.result_id = pit_laps.session_entry_id
            and timed_laps.lap_number = pit_laps.lap_number
    left join neutralised_laps
        on
            timed_laps.session_id = neutralised_laps.session_id
            and timed_laps.lap_number = neutralised_laps.lap_number

),

driver_medians as (

    select
        result_id,
        median(lap_time_ms) as driver_median_ms
    from flagged
    where lap_number > 1 and not is_pit_lap and not is_neutralised
    group by result_id

)

select
    flagged.result_id,
    flagged.session_id,
    flagged.session_type,
    flagged.lap_number,
    flagged.lap_time_ms,
    flagged.is_pit_lap,
    flagged.is_neutralised,
    coalesce(
        flagged.lap_number > 1
        and not flagged.is_pit_lap
        and not flagged.is_neutralised
        and flagged.lap_time_ms <= {{ var('slow_lap_ratio') }} * driver_medians.driver_median_ms,
        false
    ) as is_clean
from flagged
left join driver_medians on flagged.result_id = driver_medians.result_id
