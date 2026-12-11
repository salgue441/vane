with bronze as (

    select * from {{ latest_row(bronze('reference_team_standings')) }}

),

typed as (

    select
        cast(id as uuid) as id,
        source_ref,
        created_at,
        updated_at,
        cast(season_id as uuid) as season_id,
        cast(round_id as uuid) as round_id,
        cast(team_id as uuid) as team_id,
        points,
        position,
        wins,
        _op = 'd' as is_deleted,
        _lsn,
        _ingested_at
    from bronze

)

select
    id,
    source_ref,
    created_at,
    updated_at,
    season_id,
    round_id,
    team_id,
    points,
    position,
    wins,
    is_deleted,
    _lsn,
    _ingested_at
from typed
