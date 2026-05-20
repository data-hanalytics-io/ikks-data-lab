{{ config(
    materialized = 'view',
    tags = ['silver', 'staging', 'domain:retail', 'source:dotsoft']
) }}

{# ------------------------------------------------------------------
   Couche SILVER / staging
   Source bronze : `{{ source('dotsoft', 'bon_achat') }}`
   Règles : types castés (safe_cast), colonnes en snake_case,
            PII hashées (SHA-256), colonnes d'audit conservées.
   ------------------------------------------------------------------ #}

with source as (
    select * from {{ source('dotsoft', 'bon_achat') }}
),

renamed as (
    select
        safe_cast(`ID_BA` as int64) as id_ba,
        nullif(regexp_replace(trim(cast(`CODE_MAGASIN` as string)), r'\s+', ' '), '') as code_magasin,
        safe_cast(`FDATE_DEBUT` as date) as fdate_debut,
        safe_cast(`FDATE_FIN` as date) as fdate_fin,
        nullif(regexp_replace(trim(cast(`CODE_CONSOMMATEUR` as string)), r'\s+', ' '), '') as code_consommateur,
        nullif(regexp_replace(trim(cast(`CODE` as string)), r'\s+', ' '), '') as code,
        safe_cast(`ANNULE` as int64) as annule,
        safe_cast(`MONTANT_INITIAL` as numeric) as montant_initial,
        nullif(regexp_replace(trim(cast(`LIBELLE_TYPE_BON_ACHAT` as string)), r'\s+', ' '), '') as libelle_type_bon_achat,
        nullif(regexp_replace(trim(cast(`LIBELLE_TYPE_ANNULATION` as string)), r'\s+', ' '), '') as libelle_type_annulation,
        safe_cast(`ID_TICKET` as int64) as id_ticket,
        safe_cast(`CONSOMME` as int64) as consomme,
        nullif(regexp_replace(trim(cast(`CODE_RCT` as string)), r'\s+', ' '), '') as code_rct,
        safe_cast(`FDATE_UTILISATION` as date) as fdate_utilisation,
        `_source_zip` as _source_zip,
        safe_cast(`_ingested_at` as timestamp) as _ingested_at,
        '{{ invocation_id }}' as _dbt_invocation_id,
        current_timestamp()   as _stg_loaded_at
    from source
)

select * from renamed
