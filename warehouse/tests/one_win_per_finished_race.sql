-- Every Grand Prix with a complete result has exactly one winning car.
-- A car shared by two drivers (early seasons) gives two winners with the same finishing time.
select
    race_id,
    count(*) as winners,
    count(distinct coalesce(race_time_ms, -1)) as distinct_winning_times
from {{ ref('mart_race_results') }}
where session_type = 'R' and is_win
group by race_id
having count(distinct coalesce(race_time_ms, -1)) != 1

union all

select
    race_id,
    0 as winners,
    0 as distinct_winning_times
from {{ ref('mart_race_results') }}
where session_type = 'R'
group by race_id
having bool_and(is_final) and count(*) filter (where is_win) = 0
