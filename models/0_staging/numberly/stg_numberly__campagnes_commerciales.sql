{{ config(
    materialized = 'view',
    tags = ['silver', 'staging', 'domain:crm', 'source:numberly']
) }}

{# ------------------------------------------------------------------
   Couche SILVER / staging
   Source bronze : `{{ source('numberly', 'campagnes_commerciales') }}`
   Règles : types castés (safe_cast), colonnes en snake_case,
            PII hashées (SHA-256), colonnes d'audit conservées.

   Particularité Numberly : la source brute ne porte PAS de colonne
   `_ingested_at` (export GCS Parquet sans audit colonne). On
   synthétise `_ingested_at = current_timestamp()` à la construction
   de la vue staging. C'est cohérent avec un référentiel rebuild à
   chaque run dbt.
   ------------------------------------------------------------------ #}

with source as (
    select * from {{ source('numberly', 'campagnes_commerciales') }}
),

renamed as (
    select
        safe_cast(code_campagne_commerciale as int64)                                          as code_campagne_commerciale,
        safe_cast(id_marque as int64)                                                          as id_marque,
        nullif(regexp_replace(trim(cast(marque as string)), r'\s+', ' '), '')                  as marque,
        nullif(regexp_replace(trim(cast(libelle_campagne as string)), r'\s+', ' '), '')        as libelle_campagne,
        safe_cast(date_debut as date)                                                          as date_debut,
        safe_cast(date_fin as date)                                                            as date_fin,
        safe_cast(validite as int64)                                                           as validite,
        current_timestamp()                                                                    as _ingested_at,
        '{{ invocation_id }}'                                                                  as _dbt_invocation_id,
        current_timestamp()                                                                    as _stg_loaded_at
    from source
)

select * from renamed
