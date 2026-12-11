with standings as (

    {{ championship_standings('team_id') }}

)

select
    standings.race_id,
    standings.season_year,
    standings.round_number,
    races.race_name,
    races.race_date,
    standings.team_id,
    teams.team_name,
    standings.points,
    standings.wins,
    standings.podiums,
    standings.championship_position
from standings
inner join {{ ref('dim_races') }} as races on standings.race_id = races.race_id
inner join {{ ref('dim_teams') }} as teams on standings.team_id = teams.team_id
