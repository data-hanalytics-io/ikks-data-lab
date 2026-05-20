{{ config(
    materialized = 'view',
    tags = ['silver', 'staging', 'domain:retail', 'source:dotsoft']
) }}

{# ------------------------------------------------------------------
   Couche SILVER / staging
   Source bronze : `{{ source('dotsoft', 'attribututil') }}`
   Règles : types castés (safe_cast), colonnes en snake_case,
            PII hashées (SHA-256), colonnes d'audit conservées.
   ------------------------------------------------------------------ #}

with source as (
    select * from {{ source('dotsoft', 'attribututil') }}
),

renamed as (
    select
        safe_cast(`ID_DISTRIB` as int64) as id_distrib,
        safe_cast(`ID_CLIENT` as int64) as id_client,
        safe_cast(`ID_TICKET` as int64) as id_ticket,
        safe_cast(`FDATE` as date) as fdate,
        nullif(regexp_replace(trim(cast(`ATTRIBUT` as string)), r'\s+', ' '), '') as attribut,
        `_source_zip` as _source_zip,
        safe_cast(`_ingested_at` as timestamp) as _ingested_at,
        '{{ invocation_id }}' as _dbt_invocation_id,
        current_timestamp()   as _stg_loaded_at
    from source
)

select * from renamed
