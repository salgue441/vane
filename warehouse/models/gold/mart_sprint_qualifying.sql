with knockout as (

    {{ knockout_qualifying(['SQ1', 'SQ2', 'SQ3']) }}

)

select
    knockout.race_id,
    races.season_year,
    races.round_number,
    races.race_name,
    knockout.driver_id,
    drivers.full_name as driver_name,
    knockout.team_id,
    teams.team_name,
    knockout.segment_1_best_ms as sq1_best_ms,
    knockout.segment_2_best_ms as sq2_best_ms,
    knockout.segment_3_best_ms as sq3_best_ms,
    knockout.best_time_ms,
    knockout.classification_position,
    coalesce(knockout.classification_position = 1, false) as is_sprint_pole
from knockout
inner join {{ ref('dim_races') }} as races on knockout.race_id = races.race_id
inner join {{ ref('dim_drivers') }} as drivers on knockout.driver_id = drivers.driver_id
inner join {{ ref('dim_teams') }} as teams on knockout.team_id = teams.team_id
