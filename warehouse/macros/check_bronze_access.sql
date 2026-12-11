{#- Fail early and clearly when Bronze is on S3 but the profile has no S3 settings. -#}
{% macro check_bronze_access() %}
    {%- if var('bronze_root').startswith('s3://') and target.name != 's3' -%}
        {{ exceptions.raise_compiler_error(
            "bronze_root is " ~ var('bronze_root') ~ " but the profile target is '" ~ target.name
            ~ "'. Set VANE_S3_ENDPOINT, VANE_S3_ACCESS_KEY and VANE_S3_SECRET_KEY, or pass a local bronze_root."
        ) }}
    {%- endif -%}
    {{ return('select 1') }}
{% endmacro %}
