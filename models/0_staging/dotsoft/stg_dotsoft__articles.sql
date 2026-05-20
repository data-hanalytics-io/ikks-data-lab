{{ config(
    materialized = 'view',
    tags = ['silver', 'staging', 'domain:retail', 'source:dotsoft']
) }}

{# ------------------------------------------------------------------
   Couche SILVER / staging
   Source bronze : `{{ source('dotsoft', 'articles') }}`
   Règles : types castés (safe_cast), colonnes en snake_case,
            PII hashées (SHA-256), colonnes d'audit conservées.
   ------------------------------------------------------------------ #}

with source as (
    select *
    from {{ source('dotsoft', 'articles') }}
    -- Filtre direct sur la colonne TIMESTAMP (sans wrapping DATE()) pour
    -- activer le partition pruning BigQuery sur `_ingested_at`.
    -- Fenêtre de 2 jours : absorbe un éventuel retard d'ingestion J-1
    -- (weekend, loader bloqué). Le dédoublonnage final est fait en aval
    -- (cf. dim_products : qualify row_number() + filtre sur la dernière
    -- partition disponible).
    where _ingested_at >= timestamp(date_sub(current_date(), interval 2 day))
      and _ingested_at <  timestamp(date_add(current_date(), interval 1 day))
),

renamed as (
    select
        nullif(regexp_replace(trim(cast(`CODE_RCT` as string)), r'\s+', ' '), '') as code_rct,
        nullif(regexp_replace(trim(cast(`LIBELLE_PRODUIT` as string)), r'\s+', ' '), '') as libelle_produit,
        nullif(regexp_replace(trim(cast(`LIBELLE_TYPE_PRODUIT` as string)), r'\s+', ' '), '') as libelle_type_produit,
        safe_cast(`CODE_SAISON` as date) as code_saison,
        safe_cast(`LIBELLE_SAISON` as date) as libelle_saison,
        nullif(regexp_replace(trim(cast(`CODE_COLORIS` as string)), r'\s+', ' '), '') as code_coloris,
        nullif(regexp_replace(trim(cast(`LIBELLE_COLORIS_COMMERCIAL` as string)), r'\s+', ' '), '') as libelle_coloris_commercial,
        nullif(regexp_replace(trim(cast(`CODE_TAILLE` as string)), r'\s+', ' '), '') as code_taille,
        nullif(regexp_replace(trim(cast(`LIBELLE_ARTICLE` as string)), r'\s+', ' '), '') as libelle_article,
        nullif(regexp_replace(trim(cast(`CODE_ARTICLE` as string)), r'\s+', ' '), '') as code_article,
        nullif(regexp_replace(trim(cast(`LIBELLE_SECTEUR_ACTIVITE` as string)), r'\s+', ' '), '') as libelle_secteur_activite,
        nullif(regexp_replace(trim(cast(`CODE_SECTEUR_ACTIVITE` as string)), r'\s+', ' '), '') as code_secteur_activite,
        nullif(regexp_replace(trim(cast(`LIBELLE_MARQUE` as string)), r'\s+', ' '), '') as libelle_marque,
        nullif(regexp_replace(trim(cast(`CODE_MARQUE` as string)), r'\s+', ' '), '') as code_marque,
        nullif(regexp_replace(trim(cast(`LIBELLE_ACTIVITE` as string)), r'\s+', ' '), '') as libelle_activite,
        nullif(regexp_replace(trim(cast(`CODE_ACTIVITE` as string)), r'\s+', ' '), '') as code_activite,
        nullif(regexp_replace(trim(cast(`LIBELLE_GENRE` as string)), r'\s+', ' '), '') as libelle_genre,
        nullif(regexp_replace(trim(cast(`CODE_GENRE` as string)), r'\s+', ' '), '') as code_genre,
        nullif(regexp_replace(trim(cast(`LIBELLE_FAMILLE` as string)), r'\s+', ' '), '') as libelle_famille,
        nullif(regexp_replace(trim(cast(`CODE_FAMILLE` as string)), r'\s+', ' '), '') as code_famille,
        nullif(regexp_replace(trim(cast(`LIBELLE_FORME` as string)), r'\s+', ' '), '') as libelle_forme,
        nullif(regexp_replace(trim(cast(`CODE_FORME` as string)), r'\s+', ' '), '') as code_forme,
        nullif(regexp_replace(trim(cast(`LIBELLE_SOUS_FORME` as string)), r'\s+', ' '), '') as libelle_sous_forme,
        nullif(regexp_replace(trim(cast(`CODE_SOUS_FORME` as string)), r'\s+', ' '), '') as code_sous_forme,
        safe_cast(`LIBELLE_THEME_CREATION` as date) as libelle_theme_creation,
        safe_cast(`CODE_THEME_CREATION` as date) as code_theme_creation,
        nullif(regexp_replace(trim(cast(`LIBELLE_ORIGINALITE` as string)), r'\s+', ' '), '') as libelle_originalite,
        nullif(regexp_replace(trim(cast(`CODE_ORIGINALITE` as string)), r'\s+', ' '), '') as code_originalite,
        nullif(regexp_replace(trim(cast(`LIBELLE_GAMME_AGE_GROUPE` as string)), r'\s+', ' '), '') as libelle_gamme_age_groupe,
        nullif(regexp_replace(trim(cast(`CODE_GAMME_AGE_GROUPE` as string)), r'\s+', ' '), '') as code_gamme_age_groupe,
        safe_cast(`CA_NON_ARTICLE` as numeric) as ca_non_article,
        `_source_zip` as _source_zip,
        safe_cast(`_ingested_at` as timestamp) as _ingested_at,
        '{{ invocation_id }}' as _dbt_invocation_id,
        current_timestamp()   as _stg_loaded_at
    from source
)

select * from renamed
