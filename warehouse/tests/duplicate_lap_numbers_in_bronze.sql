-- Lap numbers claimed by more than one lap. stg_laps keeps the first claimant,
-- so this only warns: the build stays publishable and the offender is visible.
{{ config(severity='warn') }}

with laps as (

    select
        id,
        session_entry_id,
        lap_number
    from {{ latest_row(bronze('laps')) }}
    where _op != 'd'

)

select
    session_entry_id,
    lap_number,
    count(*) as claimants
from laps
group by session_entry_id, lap_number
having count(*) > 1
