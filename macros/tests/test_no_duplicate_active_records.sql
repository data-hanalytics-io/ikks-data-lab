{# For SCD2 snapshots: verify there is exactly one active (dbt_valid_to is null)
   record per business key. #}

{% test no_duplicate_active_records(model, business_key) %}

with active as (
    select {{ business_key }}
    from {{ model }}
    where dbt_valid_to is null
)
select {{ business_key }}, count(*) as n
from active
group by 1
having count(*) > 1

{% endtest %}
