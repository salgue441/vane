{#-
    Relation over the Bronze Parquet files of one table.

    Returns a parenthesised subquery with every Bronze column cast to its
    declared type. When the table has no files yet (first run, or no events
    for it), the same columns come back from a typed relation with zero rows,
    so every model downstream still builds. DuckDB cannot do this on its own:
    read_parquet errors on an empty glob, and allow_empty returns a single
    placeholder column. At parse time (no database access) the empty branch
    is used.
-#}
{% macro bronze(table) %}
    {%- set columns = bronze_columns(table) -%}
    {%- set pattern = var('bronze_root') ~ '/' ~ table ~ '/**/*.parquet' -%}
    {%- set ns = namespace(has_files=false) -%}
    {%- if execute -%}
        {%- set found = run_query("select count(*) as n from glob('" ~ pattern ~ "')") -%}
        {%- set ns.has_files = found.columns[0].values()[0] > 0 -%}
    {%- endif -%}
    (
    {%- if ns.has_files %}
        select
        {%- for column in columns %}
            cast({{ column[0] }} as {{ column[1] }}) as {{ column[0] }}{{ "," if not loop.last }}
        {%- endfor %}
        from read_parquet('{{ pattern }}', hive_partitioning = true, union_by_name = true)
    {%- else %}
        select
        {%- for column in columns %}
            cast(null as {{ column[1] }}) as {{ column[0] }}{{ "," if not loop.last }}
        {%- endfor %}
        where false
    {%- endif %}
    )
{%- endmacro %}

{#- Latest row per id: highest _lsn, then latest _ingested_at. Deletes keep their before-image. -#}
{% macro latest_row(relation) %}
    (
        select *
        from {{ relation }}
        qualify row_number() over (partition by id order by _lsn desc, _ingested_at desc) = 1
    )
{%- endmacro %}
