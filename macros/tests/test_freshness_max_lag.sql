{# Asserts that the max(timestamp) of a model is less than `max_lag_hours` old.
   Use on fct_* / mart-level tables to alert when upstream pipelines slip. #}

{% test freshness_max_lag(model, column_name, max_lag_hours=24) %}

with bounds as (
    select max({{ column_name }}) as latest_ts
    from {{ model }}
)
select *
from bounds
where latest_ts is null
   or timestamp_diff(current_timestamp(), latest_ts, HOUR) > {{ max_lag_hours }}

{% endtest %}
