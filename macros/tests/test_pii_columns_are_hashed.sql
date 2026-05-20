{# Compliance guard: any column flagged as PII (meta.contains_pii: true) must
   be a 64-char hex SHA256 hash, never the raw value. #}

{% test pii_columns_are_hashed(model, column_name) %}

select {{ column_name }} as value_field
from {{ model }}
where {{ column_name }} is not null
  and not regexp_contains({{ column_name }}, r'^[0-9a-f]{64}$')

{% endtest %}
