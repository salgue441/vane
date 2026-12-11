with drivers as (

    select
        id,
        reference,
        forename,
        surname,
        abbreviation,
        nationality,
        permanent_number,
        date_of_birth
    from {{ ref('stg_drivers') }}
    where not is_deleted

)

select
    id as driver_id,
    reference as driver_reference,
    forename || ' ' || surname as full_name,
    forename,
    surname,
    abbreviation as driver_code,
    nationality,
    permanent_number,
    date_of_birth
from drivers
