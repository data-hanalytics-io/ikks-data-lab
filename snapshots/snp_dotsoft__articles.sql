{% snapshot snp_dotsoft__articles %}

{{
    config(
        target_schema = 'snapshots',
        unique_key = 'article_id',
        strategy = 'timestamp',
        updated_at = 'updated_ts',
        invalidate_hard_deletes = true,
        tags = ['snapshot', 'scd2', 'domain:retail']
    )
}}

select * from {{ ref('stg_dotsoft__articles') }}

{% endsnapshot %}
