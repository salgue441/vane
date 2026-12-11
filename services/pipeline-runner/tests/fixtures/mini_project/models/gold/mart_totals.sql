select count(*) as things, sum(amount) as total from {{ ref('stg_things') }}
