-- positions_gained is grid minus finish when both exist and the start was on the grid, else null.
select result_id
from {{ ref('mart_race_results') }}
where
    positions_gained is distinct from (
        case
            when grid_position > 0 and finish_position is not null
                then grid_position - finish_position
        end
    )
    or (is_pit_lane_start and positions_gained is not null)
