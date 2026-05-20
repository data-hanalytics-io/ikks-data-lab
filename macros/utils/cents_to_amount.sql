{# Convert a value expressed in cents (or minor units) into a NUMERIC amount.
   Used by staging models to standardize monetary fields. #}

{% macro cents_to_amount(column_name, divisor=100) -%}
    safe_divide(cast({{ column_name }} as numeric), {{ divisor }})
{%- endmacro %}
