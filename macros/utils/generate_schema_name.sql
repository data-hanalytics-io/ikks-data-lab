{# ---------------------------------------------------------------------------
   generate_schema_name
   ---------------------
   Convention:
     - dev    : dev_<user>_<custom_schema>     (isolated per developer)
     - ci     : ci_pr_<pr_number>_<custom_schema>
     - prod   : prod_<custom_schema>           (e.g. prod_staging, prod_marts_retail)

   When `custom_schema_name` is null we use the target.schema as the suffix.
   This pairs with profiles.example.yml where `dataset` already includes
   the env prefix in dev (`dev_<user>`).
--------------------------------------------------------------------------- #}

{% macro generate_schema_name(custom_schema_name, node) -%}
    {%- set default_schema = target.schema -%}
    {%- set custom = (custom_schema_name or '') | trim -%}

    {%- if target.name == 'prod' -%}
        {%- if custom == '' -%}
            prod
        {%- else -%}
            prod_{{ custom | lower }}
        {%- endif -%}

    {%- elif target.name == 'ci' -%}
        {%- if custom == '' -%}
            {{ default_schema | lower }}
        {%- else -%}
            {{ default_schema | lower }}_{{ custom | lower }}
        {%- endif -%}

    {%- else -%}
        {# dev and any unknown target #}
        {%- if custom == '' -%}
            {{ default_schema | lower }}
        {%- else -%}
            {{ default_schema | lower }}_{{ custom | lower }}
        {%- endif -%}
    {%- endif -%}
{%- endmacro %}
