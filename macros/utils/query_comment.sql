{# Adds dbt metadata to every BigQuery query for traceability + cost attribution.
   Visible in BigQuery INFORMATION_SCHEMA.JOBS_BY_PROJECT.query. #}

{% macro query_comment(node) -%}
    {%- set comment_dict = {
        "app": "dbt",
        "dbt_version": dbt_version,
        "profile_name": target.profile_name,
        "target_name": target.name,
        "user": env_var('USER', 'unknown')
    } -%}
    {%- if node is not none -%}
        {%- do comment_dict.update({
            "node_id": node.unique_id,
            "node_name": node.name,
            "resource_type": node.resource_type,
            "package_name": node.package_name,
            "materialized": node.config.materialized,
            "invocation_id": invocation_id,
        }) -%}
    {%- endif -%}
    {{ tojson(comment_dict) }}
{%- endmacro %}
