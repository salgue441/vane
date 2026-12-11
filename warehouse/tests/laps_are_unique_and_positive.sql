-- Lap numbers are unique per entry and positive; recorded lap times are positive.
-- Contiguous numbering is not guaranteed by the source and is not tested.
select
    session_entry_id,
    lap_number
from {{ ref('stg_laps') }}
where not is_deleted
group by session_entry_id, lap_number
having count(*) > 1

union all

select
    session_entry_id,
    lap_number
from {{ ref('stg_laps') }}
where not is_deleted and (lap_number < 1 or lap_time_ms <= 0)
