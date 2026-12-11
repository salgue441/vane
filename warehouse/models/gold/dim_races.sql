with rounds as (

    select
        id,
        season_id,
        circuit_id,
        number,
        name,
        race_date,
        is_cancelled
    from {{ ref('stg_rounds') }}
    where not is_deleted

),

seasons as (

    select
        id,
        year
    from {{ ref('stg_seasons') }}
    where not is_deleted

),

sessions as (

    select
        id,
        round_id,
        type
    from {{ ref('stg_sessions') }}
    where not is_deleted

),

sprint_rounds as (

    select distinct round_id
    from sessions
    where type = 'SR'

),

rounds_with_results as (

    select distinct sessions.round_id
    from sessions
    inner join {{ ref('stg_session_entries') }} as entries
        on sessions.id = entries.session_id
    where sessions.type = 'R' and not entries.is_deleted

)

select
    rounds.id as race_id,
    seasons.year as season_year,
    rounds.number as round_number,
    rounds.name as race_name,
    rounds.race_date,
    rounds.circuit_id,
    circuits.circuit_name,
    circuits.country,
    sprint_rounds.round_id is not null as has_sprint,
    rounds.is_cancelled,
    rounds_with_results.round_id is not null as has_results
from rounds
inner join seasons on rounds.season_id = seasons.id
inner join {{ ref('dim_circuits') }} as circuits on rounds.circuit_id = circuits.circuit_id
left join sprint_rounds on rounds.id = sprint_rounds.round_id
left join rounds_with_results on rounds.id = rounds_with_results.round_id
