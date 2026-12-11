with teams as (

    select
        id,
        reference,
        name,
        nationality
    from {{ ref('stg_teams') }}
    where not is_deleted

)

select
    id as team_id,
    reference as team_reference,
    name as team_name,
    nationality
from teams
