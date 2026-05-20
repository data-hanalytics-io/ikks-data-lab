{{ config(
    materialized = 'view',
    tags = ['silver', 'staging', 'domain:retail', 'source:dotsoft', 'pii']
) }}

{# ------------------------------------------------------------------
   Couche SILVER / staging
   Source bronze : `{{ source('dotsoft', 'magasin') }}`
   Règles : types castés (safe_cast), colonnes en snake_case,
            PII hashées (SHA-256), colonnes d'audit conservées.
   ------------------------------------------------------------------ #}

with source as (
    select * from {{ source('dotsoft', 'magasin') }}
),

renamed as (
    select
        nullif(regexp_replace(trim(cast(`CODE_MAGASIN` as string)), r'\s+', ' '), '') as code_magasin,
        nullif(regexp_replace(trim(cast(`NOM_BOUTIQUE` as string)), r'\s+', ' '), '') as nom_boutique,
        nullif(regexp_replace(trim(cast(`STATUT_BOUTIQUE` as string)), r'\s+', ' '), '') as statut_boutique,
        nullif(regexp_replace(trim(cast(`GROUPE` as string)), r'\s+', ' '), '') as groupe,
        nullif(regexp_replace(trim(cast(`ENTITE_DISTRIBUTION` as string)), r'\s+', ' '), '') as entite_distribution,
        nullif(regexp_replace(trim(cast(`ENSEIGNE` as string)), r'\s+', ' '), '') as enseigne,
        nullif(regexp_replace(trim(cast(`PAYS` as string)), r'\s+', ' '), '') as pays,
        nullif(regexp_replace(trim(cast(`REGION` as string)), r'\s+', ' '), '') as region,
        nullif(regexp_replace(trim(cast(`GRANDE_REGION` as string)), r'\s+', ' '), '') as grande_region,
        nullif(regexp_replace(trim(cast(`CANAL_DE_VENTE` as string)), r'\s+', ' '), '') as canal_de_vente,
        nullif(regexp_replace(trim(cast(`CODE_POSTAL` as string)), r'\s+', ' '), '') as code_postal,
        to_hex(sha256(lower(trim(cast(`ADRESSE` as string))))) as adresse_hash,
        nullif(regexp_replace(trim(cast(`VILLE` as string)), r'\s+', ' '), '') as ville,
        safe_cast(`OUVERTURE_DOMINICAL` as date) as ouverture_dominical,
        safe_cast(`HORAIRE_OUVERTURE` as date) as horaire_ouverture,
        nullif(regexp_replace(trim(cast(`ADRESSE_EMAIL_MAGASIN` as string)), r'\s+', ' '), '') as adresse_email_magasin,
        to_hex(sha256(regexp_replace(coalesce(cast(`TELEPHONE` as string), ''), r'\\D', ''))) as telephone_hash,
        safe_cast(`DATE_OUVERTURE` as date) as date_ouverture,
        safe_cast(`DATE_FERMETURE` as date) as date_fermeture,
        nullif(regexp_replace(trim(cast(`CODE_LANGUE` as string)), r'\s+', ' '), '') as code_langue,
        `_source_zip` as _source_zip,
        safe_cast(`_ingested_at` as timestamp) as _ingested_at,
        '{{ invocation_id }}' as _dbt_invocation_id,
        current_timestamp()   as _stg_loaded_at
    from source
)

select * from renamed
