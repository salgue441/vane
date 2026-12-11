with history as (

    -- first_lsn is when the lap first appeared; it survives later updates.
    select
        *,
        min(_lsn) over (partition by id) as first_lsn
    from {{ bronze('laps') }}

),

bronze as (

    select * from {{ latest_row('history') }}

),

typed as (

    select
        cast(id as uuid) as id,
        source_ref,
        created_at,
        updated_at,
        cast(session_entry_id as uuid) as session_entry_id,
        lap_number,
        position,
        lap_time_ms,
        is_deleted as is_lap_deleted,
        _op = 'd' as is_deleted,
        _lsn,
        _ingested_at,
        first_lsn
    from bronze

),

-- A lap number belongs to the lap that claimed it first. The consumer
-- quarantines later claimants, but forgets what it has seen when it restarts.
claimed as (

    select *
    from typed
    qualify
        is_deleted
        or row_number() over (
            partition by session_entry_id, lap_number, is_deleted
            order by first_lsn, id
        ) = 1

)

select
    id,
    source_ref,
    created_at,
    updated_at,
    session_entry_id,
    lap_number,
    position,
    lap_time_ms,
    is_lap_deleted,
    is_deleted,
    _lsn,
    _ingested_at
from claimed
