{# Canonical text normalization used across staging:
     - trim whitespace
     - collapse multiple spaces
     - cast empty strings to NULL
#}

{% macro clean_string(column_name) -%}
    nullif(
        regexp_replace(trim(cast({{ column_name }} as string)), r'\s+', ' '),
        ''
    )
{%- endmacro %}
