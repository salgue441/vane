{#-
    Championship standings computed from mart_race_results.

    `key` is the competitor column (driver_id or team_id). One row per
    competitor per held round of a season, from the round of their first start
    or point onward. Points are cumulative over race and sprint results; wins
    and podiums count Grand Prix races only. The position ranks by points, then
    by countback: most wins, then most second places, and so on down to tenth
    places (race finishing positions only). Competitors still equal after the
    countback share a position.

    For drivers the latest team up to each round is carried along as team_id.
-#}
{% macro championship_standings(key) %}
    {%- set carry_team = key != 'team_id' -%}
    with results as (

        select
            race_id,
            season_year,
            round_number,
            race_date,
            session_id,
            session_type,
            {{ key }},
            {%- if carry_team %}
            team_id,
            {%- endif %}
            finish_position,
            coalesce(points, 0) as points,
            coalesce(result_status, '') not in (
                'did_not_start', 'did_not_qualify', 'did_not_prequalify'
            ) as started
        from {{ ref('mart_race_results') }}
        where is_final

    ),

    held_rounds as (

        select distinct
            race_id,
            season_year,
            round_number,
            race_date
        from results
        where session_type = 'R'

    ),

    indexed_rounds as (

        select
            race_id,
            season_year,
            round_number,
            row_number() over (
                partition by season_year order by race_date, round_number, race_id
            ) as round_index
        from held_rounds

    ),

    per_round as (

        select
            results.race_id,
            results.season_year,
            results.{{ key }},
            indexed_rounds.round_index,
            sum(results.points) as points,
            count(distinct results.session_id)
                filter (where results.session_type = 'R' and results.finish_position = 1)
                as wins,
            count(*)
                filter (where results.session_type = 'R' and results.finish_position <= 3)
                as podiums,
            {%- for place in range(1, 11) %}
            count(*)
                filter (where results.session_type = 'R' and results.finish_position = {{ place }})
                as place_{{ place }},
            {%- endfor %}
            bool_or(results.started or results.points > 0) as took_part
            {%- if carry_team %},
            arg_max(results.team_id, results.session_type = 'R') as team_id
            {%- endif %}
        from results
        inner join indexed_rounds on results.race_id = indexed_rounds.race_id
        group by results.race_id, results.season_year, results.{{ key }}, indexed_rounds.round_index

    ),

    first_round as (

        select
            season_year,
            {{ key }},
            min(round_index) as first_index
        from per_round
        where took_part
        group by season_year, {{ key }}

    ),

    spine as (

        select
            indexed_rounds.race_id,
            indexed_rounds.season_year,
            indexed_rounds.round_index,
            first_round.{{ key }}
        from indexed_rounds
        inner join first_round
            on
                indexed_rounds.season_year = first_round.season_year
                and indexed_rounds.round_index >= first_round.first_index

    ),

    filled as (

        select
            spine.race_id,
            spine.season_year,
            spine.round_index,
            spine.{{ key }},
            coalesce(per_round.points, 0) as points,
            coalesce(per_round.wins, 0) as wins,
            coalesce(per_round.podiums, 0) as podiums,
            {%- for place in range(1, 11) %}
            coalesce(per_round.place_{{ place }}, 0) as place_{{ place }}
            {%- if not loop.last %},{% endif %}
            {%- endfor %}
            {%- if carry_team %},
            per_round.team_id
            {%- endif %}
        from spine
        left join per_round
            on
                spine.race_id = per_round.race_id
                and spine.{{ key }} = per_round.{{ key }}

    ),

    cumulative as (

        select
            race_id,
            season_year,
            round_index,
            {{ key }},
            {%- set frame = "partition by season_year, " ~ key ~ " order by round_index rows unbounded preceding" %}
            sum(points) over ({{ frame }}) as points,
            sum(wins) over ({{ frame }}) as wins,
            sum(podiums) over ({{ frame }}) as podiums,
            {%- for place in range(1, 11) %}
            sum(place_{{ place }}) over ({{ frame }}) as place_{{ place }}
            {%- if not loop.last %},{% endif %}
            {%- endfor %}
            {%- if carry_team %},
            last_value(team_id ignore nulls) over ({{ frame }}) as team_id
            {%- endif %}
        from filled

    )

    select
        cumulative.race_id,
        cumulative.season_year,
        indexed_rounds.round_number,
        cumulative.{{ key }},
        {%- if carry_team %}
        cumulative.team_id,
        {%- endif %}
        cumulative.points,
        cumulative.wins,
        cumulative.podiums,
        rank() over (
            partition by cumulative.race_id
            order by
                cumulative.points desc,
                cumulative.wins desc
                {%- for place in range(2, 11) %},
                cumulative.place_{{ place }} desc
                {%- endfor %}
        ) as championship_position
    from cumulative
    inner join indexed_rounds on cumulative.race_id = indexed_rounds.race_id
{% endmacro %}
