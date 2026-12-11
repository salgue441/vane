with circuits as (

    select
        id,
        reference,
        name,
        locality,
        country,
        country_code
    from {{ ref('stg_circuits') }}
    where not is_deleted

)

select
    id as circuit_id,
    reference as circuit_reference,
    name as circuit_name,
    locality,
    country,
    country_code
from circuits
