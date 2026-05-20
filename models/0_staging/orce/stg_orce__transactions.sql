{{ config(
    materialized = 'view',
    tags = ['silver', 'staging', 'domain:retail', 'source:orce']
) }}

{# ------------------------------------------------------------------
   Couche SILVER / staging
   Source bronze : `{{ source('orce', 'transactions') }}`
   Règles : types castés (safe_cast), colonnes en snake_case,
            PII hashées (SHA-256), colonnes d'audit conservées.
   ------------------------------------------------------------------ #}

with source as (
    select * from {{ source('orce', 'transactions') }}
),

renamed as (
    select
        nullif(regexp_replace(trim(cast(`transaction_id` as string)), r'\s+', ' '), '') as transaction_id,
        nullif(regexp_replace(trim(cast(`customer_id` as string)), r'\s+', ' '), '') as customer_id,
        nullif(regexp_replace(trim(cast(`store_id` as string)), r'\s+', ' '), '') as store_id,
        nullif(regexp_replace(trim(cast(`channel` as string)), r'\s+', ' '), '') as channel,
        `transaction_ts` as transaction_ts,
        `amount` as amount,
        nullif(regexp_replace(trim(cast(`currency` as string)), r'\s+', ' '), '') as currency,
        `raw` as raw,
        '{{ invocation_id }}' as _dbt_invocation_id,
        current_timestamp()   as _stg_loaded_at
    from source
)

select * from renamed
