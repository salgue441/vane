{#-
    Compared standings points, one row per race and competitor.

    `entity` is 'driver' or 'team'. Compared for every race that has reference
    standings, over the union of the competitors on either side (a competitor
    missing from one side has zero points there). Races whose season history is
    incomplete in the warehouse (fewer rounds loaded than the round number, as
    in a partial load) are skipped because the cumulative points cannot match;
    set the var reconcile_incomplete_seasons to compare them anyway.
-#}
{% macro reconciliation_compared(entity) %}
    {%- set key = entity ~ '_id' -%}
    {%- set reference = 'stg_reference_' ~ entity ~ '_standings' -%}
    {%- set computed = 'mart_' ~ entity ~ '_standings' -%}
    with reference as (

        select
            round_id as race_id,
            {{ key }},
            points as reference_points
        from {{ ref(reference) }}
        where not is_deleted

    ),

    comparable_races as (

        select
            races.race_id,
            races.season_year,
            races.round_number
        from {{ ref('dim_races') }} as races
        where
            races.race_id in (select race_id from reference)
            and (
                {{ var('reconcile_incomplete_seasons', false) }}
                or (
                    select count(*)
                    from {{ ref('dim_races') }} as earlier
                    where
                        earlier.season_year = races.season_year
                        and not earlier.is_cancelled
                        and earlier.race_date <= races.race_date
                ) = races.round_number
            )

    ),

    computed as (

        select
            race_id,
            {{ key }},
            points as computed_points
        from {{ ref(computed) }}

    )

    select
            comparable_races.season_year,
            comparable_races.round_number,
            coalesce(reference.race_id, computed.race_id) as race_id,
            coalesce(reference.{{ key }}, computed.{{ key }}) as {{ key }},
            coalesce(reference.reference_points, 0) as reference_points,
            coalesce(computed.computed_points, 0) as computed_points
        from reference
        full outer join computed
            on reference.race_id = computed.race_id and reference.{{ key }} = computed.{{ key }}
        inner join comparable_races
            on coalesce(reference.race_id, computed.race_id) = comparable_races.race_id
{% endmacro %}

{#-
    Rows where computed points differ from the reference. A mismatch is
    tolerated only when the (entity, season) pair is in the
    reconciliation_exceptions seed AND the computed points are higher than the
    reference points (the documented rules only ever remove points).
-#}
{% macro reconciliation_mismatches(entity) %}
    {%- set key = entity ~ '_id' -%}
    with compared as (

        {{ reconciliation_compared(entity) }}

    )

    select
        compared.season_year,
        compared.round_number,
        compared.{{ key }},
        compared.reference_points,
        compared.computed_points
    from compared
    where
        compared.computed_points != compared.reference_points
        and not exists (
            select 1
            from {{ ref('reconciliation_exceptions') }} as exceptions
            where
                exceptions.entity = '{{ entity }}'
                and exceptions.season_year = compared.season_year
                and compared.computed_points > compared.reference_points
        )
{% endmacro %}

{#- Exceptions whose season is compared but shows no mismatch at all: they are stale. -#}
{% macro stale_reconciliation_exceptions() %}
    {%- for entity in ['driver', 'team'] %}
    {{ "union all" if not loop.first }}
    select
        exceptions.entity,
        exceptions.season_year,
        exceptions.rule
    from {{ ref('reconciliation_exceptions') }} as exceptions
    where
        exceptions.entity = '{{ entity }}'
        and exists (
            select 1
            from ({{ reconciliation_compared(entity) }}) as seen
            where seen.season_year = exceptions.season_year
        )
        and not exists (
            select 1
            from ({{ reconciliation_compared(entity) }}) as differing
            where
                differing.season_year = exceptions.season_year
                and differing.computed_points != differing.reference_points
        )
    {%- endfor %}
{% endmacro %}

{#-
    Rows where the computed championship position differs from the reference
    position, restricted to the cases where the two are comparable:
    - competitors whose points are not shared with another competitor in the
      round (the source breaks ties by rules finer than the countback here);
    - rounds in which no competitor with points is excluded from the
      championship (a null reference position), because excluding one shifts
      everyone below;
    - seasons not in the reconciliation_exceptions seed, where points differ.
-#}
{% macro reconciliation_position_mismatches(entity) %}
    {%- set key = entity ~ '_id' -%}
    with reference as (

        select
            round_id as race_id,
            {{ key }},
            position as reference_position,
            points as reference_points
        from {{ ref('stg_reference_' ~ entity ~ '_standings') }}
        where not is_deleted

    ),

    computed as (

        select
            race_id,
            season_year,
            round_number,
            {{ key }},
            championship_position,
            count(*) over (partition by race_id, points) as competitors_on_points
        from {{ ref('mart_' ~ entity ~ '_standings') }}

    ),

    rounds_with_excluded as (

        select distinct race_id
        from reference
        where reference_position is null and reference_points > 0

    ),

    comparable_races as (

        select distinct race_id
        from ({{ reconciliation_compared(entity) }})

    )

    select
        computed.season_year,
        computed.round_number,
        computed.{{ key }},
        computed.championship_position,
        reference.reference_position
    from computed
    inner join reference
        on computed.race_id = reference.race_id and computed.{{ key }} = reference.{{ key }}
    where
        reference.reference_position is not null
        and computed.competitors_on_points = 1
        and computed.race_id not in (select race_id from rounds_with_excluded)
        and computed.season_year not in (
            select season_year
            from {{ ref('reconciliation_exceptions') }}
            where entity = '{{ entity }}'
        )
        and computed.race_id in (select race_id from comparable_races)
        and computed.championship_position != reference.reference_position
{% endmacro %}
