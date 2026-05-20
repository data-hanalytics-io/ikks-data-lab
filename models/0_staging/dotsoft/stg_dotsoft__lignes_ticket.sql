{{ config(
    materialized = 'view',
    tags = ['silver', 'staging', 'domain:retail', 'source:dotsoft']
) }}

{# ------------------------------------------------------------------
   Couche SILVER / staging
   Source bronze : `{{ source('dotsoft', 'lignes_ticket') }}`
   Règles : types castés (safe_cast), colonnes en snake_case,
            PII hashées (SHA-256), colonnes d'audit conservées.
   ------------------------------------------------------------------ #}

with source as (
    select * from {{ source('dotsoft', 'lignes_ticket') }}
),

renamed as (
    select
        safe_cast(`ID_LIGNE` as int64) as id_ligne,
        safe_cast(`ID_TICKET` as int64) as id_ticket,
        nullif(regexp_replace(trim(cast(`CODE_RCT` as string)), r'\s+', ' '), '') as code_rct,
        safe_cast(`QUANTITE_NETTE` as numeric) as quantite_nette,
        safe_cast(`QUANTITE_VENDUE` as numeric) as quantite_vendue,
        safe_cast(`QUANTITE_RETOURNEE` as numeric) as quantite_retournee,
        safe_cast(`MONTANT_NET_TTC_EURO` as numeric) as montant_net_ttc_euro,
        safe_cast(`MONTANT_NET_TTC_DEVISE` as numeric) as montant_net_ttc_devise,
        safe_cast(`MONTANT_REMISE_TTC_EURO` as numeric) as montant_remise_ttc_euro,
        safe_cast(`MONTANT_REMISE_TTC_DEVISE` as numeric) as montant_remise_ttc_devise,
        safe_cast(`MONTANT_NET_HT_EURO` as numeric) as montant_net_ht_euro,
        safe_cast(`MONTANT_NET_HT_DEVISE` as numeric) as montant_net_ht_devise,
        safe_cast(`MONTANT_REMISE_HT_EURO` as numeric) as montant_remise_ht_euro,
        safe_cast(`MONTANT_REMISE_HT_DEVISE` as numeric) as montant_remise_ht_devise,
        nullif(regexp_replace(trim(cast(`LIBELLE_REMISE` as string)), r'\s+', ' '), '') as libelle_remise,
        safe_cast(`TAUX_TVA` as numeric) as taux_tva,
        nullif(regexp_replace(trim(cast(`CODE_PROMOTION_MANUELLE` as string)), r'\s+', ' '), '') as code_promotion_manuelle,
        nullif(regexp_replace(trim(cast(`CODE_CAMPGANE_PRINCIPAL` as string)), r'\s+', ' '), '') as code_campgane_principal,
        nullif(regexp_replace(trim(cast(`CODE_CAMPGANE_SECONDAIRE` as string)), r'\s+', ' '), '') as code_campgane_secondaire,
        safe_cast(`MARGE_CLIENT` as numeric) as marge_client,
        `_source_zip` as _source_zip,
        safe_cast(`_ingested_at` as timestamp) as _ingested_at,
        '{{ invocation_id }}' as _dbt_invocation_id,
        current_timestamp()   as _stg_loaded_at
    from source
)

select * from renamed
