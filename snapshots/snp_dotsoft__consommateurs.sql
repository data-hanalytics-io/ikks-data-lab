{% snapshot snp_dotsoft__consommateurs %}

{{
    config(
        target_schema = 'snapshots',
        unique_key = 'customer_dotsoft_id',
        strategy = 'timestamp',
        updated_at = 'updated_ts',
        invalidate_hard_deletes = true,
        tags = ['snapshot', 'scd2', 'domain:retail', 'source:dotsoft', 'pii']
    )
}}

{# SCD2 snapshot of Dotsoft customers (PII hashed already in staging). #}
select * from {{ ref('stg_dotsoft__consommateurs') }}

{% endsnapshot %}
