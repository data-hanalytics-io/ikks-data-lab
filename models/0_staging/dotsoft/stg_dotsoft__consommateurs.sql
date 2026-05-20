{{ config(
    materialized = 'view',
    tags = ['silver', 'staging', 'domain:retail', 'source:dotsoft', 'pii']
) }}

{# ------------------------------------------------------------------
   Couche SILVER / staging
   Source bronze : `{{ source('dotsoft', 'consommateurs') }}`
   Règles : types castés (safe_cast), colonnes en snake_case,
            PII hashées (SHA-256), colonnes d'audit conservées.
   ------------------------------------------------------------------ #}

with source as (
    select * from {{ source('dotsoft', 'consommateurs') }}
),

renamed as (
    select
        safe_cast(`id_client` as int64) as id_client,
        safe_cast(`id_magasin_origine` as int64) as id_magasin_origine,
        safe_cast(`id_magasin_appartenance` as int64) as id_magasin_appartenance,
        safe_cast(`dCreationCompte` as timestamp) as d_creation_compte,
        nullif(regexp_replace(trim(cast(`segment` as string)), r'\s+', ' '), '') as segment,
        nullif(regexp_replace(trim(cast(`civilite_court` as string)), r'\s+', ' '), '') as civilite_court,
        nullif(regexp_replace(trim(cast(`civilite_long` as string)), r'\s+', ' '), '') as civilite_long,
        to_hex(sha256(lower(trim(cast(`nom` as string))))) as nom_hash,
        to_hex(sha256(lower(trim(cast(`prenom` as string))))) as prenom_hash,
        to_hex(sha256(lower(trim(cast(`adresse1` as string))))) as adresse1_hash,
        nullif(regexp_replace(trim(cast(`cp` as string)), r'\s+', ' '), '') as cp,
        nullif(regexp_replace(trim(cast(`ville` as string)), r'\s+', ' '), '') as ville,
        nullif(regexp_replace(trim(cast(`departement` as string)), r'\s+', ' '), '') as departement,
        nullif(regexp_replace(trim(cast(`pays` as string)), r'\s+', ' '), '') as pays,
        safe_cast(`dNaissance` as timestamp) as d_naissance,
        safe_cast(`aEnfant` as int64) as a_enfant,
        to_hex(sha256(regexp_replace(coalesce(cast(`TelFixe` as string), ''), r'\\D', ''))) as tel_fixe_hash,
        to_hex(sha256(regexp_replace(coalesce(cast(`TelMobile` as string), ''), r'\\D', ''))) as tel_mobile_hash,
        nullif(regexp_replace(trim(cast(`sms_valide` as string)), r'\s+', ' '), '') as sms_valide,
        safe_cast(`consentement_sms` as int64) as consentement_sms,
        safe_cast(`consentement_sms_date` as date) as consentement_sms_date,
        to_hex(sha256(lower(trim(cast(`email` as string))))) as email_hash,
        nullif(regexp_replace(trim(cast(`email_invalide` as string)), r'\s+', ' '), '') as email_invalide,
        safe_cast(`consentement_email` as int64) as consentement_email,
        safe_cast(`consentement_email_date` as date) as consentement_email_date,
        safe_cast(`consentement_email_partenaire` as int64) as consentement_email_partenaire,
        safe_cast(`consentement_email_partenaire_dt` as int64) as consentement_email_partenaire_dt,
        nullif(regexp_replace(trim(cast(`adresse_valide` as string)), r'\s+', ' '), '') as adresse_valide,
        safe_cast(`consentement_postal` as int64) as consentement_postal,
        safe_cast(`consentement_postal_date` as date) as consentement_postal_date,
        safe_cast(`date_collecte_email` as date) as date_collecte_email,
        safe_cast(`date_collecte_sms` as date) as date_collecte_sms,
        safe_cast(`date_collecte_postal` as date) as date_collecte_postal,
        nullif(regexp_replace(trim(cast(`langue_communication` as string)), r'\s+', ' '), '') as langue_communication,
        safe_cast(`dModificationCompte` as timestamp) as d_modification_compte,
        safe_cast(`consentement_postal_aff` as int64) as consentement_postal_aff,
        safe_cast(`consentement_postal_aff_date` as date) as consentement_postal_aff_date,
        safe_cast(`consentement_postal_partenaire` as int64) as consentement_postal_partenaire,
        safe_cast(`consentement_postal_partenaire_dt` as int64) as consentement_postal_partenaire_dt,
        safe_cast(`consentement_email_aff` as int64) as consentement_email_aff,
        safe_cast(`consentement_email_aff_date` as date) as consentement_email_aff_date,
        safe_cast(`consentement_sms_partenaire` as int64) as consentement_sms_partenaire,
        safe_cast(`consentement_sms_partenaire_dt` as int64) as consentement_sms_partenaire_dt,
        safe_cast(`consentement_sms_aff` as int64) as consentement_sms_aff,
        safe_cast(`consentement_sms_aff_date` as date) as consentement_sms_aff_date,
        nullif(regexp_replace(trim(cast(`code_client_eshop` as string)), r'\s+', ' '), '') as code_client_eshop,
        nullif(regexp_replace(trim(cast(`code_compte_fidelite` as string)), r'\s+', ' '), '') as code_compte_fidelite,
        nullif(regexp_replace(trim(cast(`code_client_pos` as string)), r'\s+', ' '), '') as code_client_pos,
        nullif(regexp_replace(trim(cast(`top_eshop` as string)), r'\s+', ' '), '') as top_eshop,
        `_source_zip` as _source_zip,
        safe_cast(`_ingested_at` as timestamp) as _ingested_at,
        '{{ invocation_id }}' as _dbt_invocation_id,
        current_timestamp()   as _stg_loaded_at
    from source
)

select * from renamed
