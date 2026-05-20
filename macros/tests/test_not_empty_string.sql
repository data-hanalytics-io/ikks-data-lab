{# Asserts that a STRING column has no empty or whitespace-only values
   (NULLs are caught by the standard `not_null` test). #}

{% test not_empty_string(model, column_name) %}

with validation as (
    select {{ column_name }} as value_field
    from {{ model }}
    where {{ column_name }} is not null
)
select *
from validation
where trim(value_field) = ''

{% endtest %}
