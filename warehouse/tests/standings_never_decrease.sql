-- Cumulative points, wins and podiums never go down from one round to the next.
with ordered as (

    select
        driver_id,
        season_year,
        race_date,
        round_number,
        points,
        wins,
        podiums,
        lag(points) over w as previous_points,
        lag(wins) over w as previous_wins,
        lag(podiums) over w as previous_podiums
    from {{ ref('mart_driver_standings') }}
    window w as (partition by driver_id, season_year order by race_date, round_number)

)

select
    driver_id,
    season_year,
    round_number
from ordered
where points < previous_points or wins < previous_wins or podiums < previous_podiums
