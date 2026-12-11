with standings as (

    {{ championship_standings('driver_id') }}

)

select
    standings.race_id,
    standings.season_year,
    standings.round_number,
    races.race_name,
    races.race_date,
    standings.driver_id,
    drivers.full_name as driver_name,
    drivers.driver_code,
    standings.team_id,
    teams.team_name,
    standings.points,
    standings.wins,
    standings.podiums,
    standings.championship_position
from standings
inner join {{ ref('dim_races') }} as races on standings.race_id = races.race_id
inner join {{ ref('dim_drivers') }} as drivers on standings.driver_id = drivers.driver_id
left join {{ ref('dim_teams') }} as teams on standings.team_id = teams.team_id
