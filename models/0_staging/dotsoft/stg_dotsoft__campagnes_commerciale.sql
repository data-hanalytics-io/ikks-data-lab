{{ config(
    materialized = 'view',
    tags = ['silver', 'staging', 'domain:retail', 'source:dotsoft']
) }}

{# ------------------------------------------------------------------
   Couche SILVER / staging
   Source bronze : `{{ source('dotsoft', 'campagnes_commerciale') }}`
   Règles : types castés (safe_cast), colonnes en snake_case,
            PII hashées (SHA-256), colonnes d'audit conservées.
   ------------------------------------------------------------------ #}

with source as (
    select * from {{ source('dotsoft', 'campagnes_commerciale') }}
),

renamed as (
    select
        nullif(regexp_replace(trim(cast(`CODE_CAMPAGNE_COMMERCIALE` as string)), r'\s+', ' '), '') as code_campagne_commerciale,
        nullif(regexp_replace(trim(cast(`LIBELLE_CAMPAGNE_COMMERCIALE` as string)), r'\s+', ' '), '') as libelle_campagne_commerciale,
        safe_cast(`DATE_DEBUT` as date) as date_debut,
        safe_cast(`DATE_FIN` as date) as date_fin,
        safe_cast(`NB_BOUTIQUES_PARTICIPANTES` as numeric) as nb_boutiques_participantes,
        nullif(regexp_replace(trim(cast(`CODE_EAN` as string)), r'\s+', ' '), '') as code_ean,
        nullif(regexp_replace(trim(cast(`CODE_PROMO_WES` as string)), r'\s+', ' '), '') as code_promo_wes,
        `_source_zip` as _source_zip,
        safe_cast(`_ingested_at` as timestamp) as _ingested_at,
        '{{ invocation_id }}' as _dbt_invocation_id,
        current_timestamp()   as _stg_loaded_at
    from source
)

select * from renamed
