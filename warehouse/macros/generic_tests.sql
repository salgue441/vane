{#- Passes when no combination of the given columns occurs twice (nulls are not compared). -#}
{% test unique_combination(model, columns) %}

select
    {%- for column in columns %}
    {{ column }}{{ "," if not loop.last }}
    {%- endfor %},
    count(*) as occurrences
from {{ model }}
group by
    {%- for column in columns %}
    {{ column }}{{ "," if not loop.last }}
    {%- endfor %}
having count(*) > 1

{% endtest %}
