{#-
    Knockout qualifying classification for one family of sessions.

    `segments` are the session types of the three segments, in order, for
    example ['Q1', 'Q2', 'Q3']. One row per race and driver. The position stored
    on an entry is the driver's rank in that segment among everyone who took
    part in it, so the classification is the position in the deepest segment
    the driver reached: Q3 positions 1-10, Q2 positions 11-15, Q1 the rest.
    Best times ignore laps deleted by the stewards and non-positive times.
-#}
{% macro knockout_qualifying(segments) %}
    with segment_entries as (

        select
            sessions.round_id as race_id,
            entries.id as entry_id,
            entries.driver_id,
            entries.team_id,
            entries.position,
            case sessions.type
                {%- for segment in segments %}
                when '{{ segment }}' then {{ loop.index }}
                {%- endfor %}
            end as depth
        from {{ ref('stg_sessions') }} as sessions
        inner join {{ ref('stg_session_entries') }} as entries
            on sessions.id = entries.session_id
        where
            not sessions.is_deleted
            and not entries.is_deleted
            and sessions.type in ({% for segment in segments %}'{{ segment }}'{{ ", " if not loop.last }}{% endfor %})

    ),

    entry_best as (

        select
            session_entry_id,
            min(lap_time_ms) as best_ms
        from {{ ref('stg_laps') }}
        where not is_deleted and not is_lap_deleted and lap_time_ms > 0
        group by session_entry_id

    ),

    timed as (

        select
            segment_entries.race_id,
            segment_entries.driver_id,
            segment_entries.team_id,
            segment_entries.position,
            segment_entries.depth,
            entry_best.best_ms
        from segment_entries
        left join entry_best on segment_entries.entry_id = entry_best.session_entry_id

    )

    select
        race_id,
        driver_id,
        arg_max(team_id, depth) as team_id,
        min(best_ms) filter (where depth = 1) as segment_1_best_ms,
        min(best_ms) filter (where depth = 2) as segment_2_best_ms,
        min(best_ms) filter (where depth = 3) as segment_3_best_ms,
        min(best_ms) as best_time_ms,
        arg_max(position, depth) as classification_position
    from timed
    group by race_id, driver_id
{% endmacro %}
