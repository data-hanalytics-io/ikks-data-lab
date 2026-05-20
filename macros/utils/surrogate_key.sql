{# Wrapper around dbt_utils.generate_surrogate_key with NULL-safe defaults
   so we always get a deterministic key even when some columns are null. #}

{% macro surrogate_key(columns) -%}
    {%- set safe_cols = [] -%}
    {%- for c in columns -%}
        {%- do safe_cols.append("coalesce(cast(" ~ c ~ " as string), '__null__')") -%}
    {%- endfor -%}
    {{ dbt_utils.generate_surrogate_key(safe_cols) }}
{%- endmacro %}
