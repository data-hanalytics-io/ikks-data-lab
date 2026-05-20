{# Hook used post-build in prod to grant read access to BI consumers.
   Triggered via on-run-end inside marts; kept here to centralize policy. #}

{% macro grant_select_to_readers() %}
    {% if target.name == 'prod' %}
        {% set grant_sql %}
            grant `roles/bigquery.dataViewer`
            on schema `{{ target.project }}.{{ this.schema }}`
            to "group:data-consumers@ikks.com",
               "group:analytics@ikks.com";
        {% endset %}
        {% do log("Granting reader roles on " ~ this.schema, info=true) %}
        {% do run_query(grant_sql) %}
    {% endif %}
{% endmacro %}
