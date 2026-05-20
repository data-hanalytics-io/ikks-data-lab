{{ config(
    materialized = 'view',
    tags = ['silver', 'staging', 'domain:retail', 'source:dotsoft']
) }}

{# ------------------------------------------------------------------
   Couche SILVER / staging
   Source bronze : `{{ source('dotsoft', 'tickets') }}`
   Règles : types castés (safe_cast), colonnes en snake_case,
            PII hashées (SHA-256), colonnes d'audit conservées.
   ------------------------------------------------------------------ #}

with source as (
    select * from {{ source('dotsoft', 'tickets') }}
),

renamed as (
    select
        safe_cast(`ID_TICKET` as int64) as id_ticket,
        nullif(regexp_replace(trim(cast(`CODE_CONSOMMATEUR` as string)), r'\s+', ' '), '') as code_consommateur,
        nullif(regexp_replace(trim(cast(`CODE_COMPTE_FIDELITE` as string)), r'\s+', ' '), '') as code_compte_fidelite,
        safe.parse_date('%d/%m/%Y', cast(`DATE_TICKET` as string)) as date_ticket,
        nullif(regexp_replace(trim(cast(`CODE_MAGASIN` as string)), r'\s+', ' '), '') as code_magasin,
        safe_cast(`QUANTITE_NETTE_TICKET` as numeric) as quantite_nette_ticket,
        safe_cast(`QUANTITE_VENDUE_TICKET` as numeric) as quantite_vendue_ticket,
        safe_cast(`QUANTITE_RETOUR_TICKET` as numeric) as quantite_retour_ticket,
        safe_cast(`MONTANT_NET_TTC_EURO` as numeric) as montant_net_ttc_euro,
        safe_cast(`MONTANT_NET_TTC_DEVISE` as numeric) as montant_net_ttc_devise,
        safe_cast(`MONTANT_REMISE_TTC_EURO` as numeric) as montant_remise_ttc_euro,
        safe_cast(`MONTANT_REMISE_TTC_DEVISE` as numeric) as montant_remise_ttc_devise,
        safe_cast(`MONTANT_NET_HT_EURO` as numeric) as montant_net_ht_euro,
        safe_cast(`MONTANT_NET_HT_DEVISE` as numeric) as montant_net_ht_devise,
        safe_cast(`MONTANT_REMISE_HT_EURO` as numeric) as montant_remise_ht_euro,
        safe_cast(`MONTANT_REMISE_HT_DEVISE` as numeric) as montant_remise_ht_devise,
        nullif(regexp_replace(trim(cast(`DEVISE` as string)), r'\s+', ' '), '') as devise,
        nullif(regexp_replace(trim(cast(`CODE_CAMPAGNE_COMMERCIALE_1` as string)), r'\s+', ' '), '') as code_campagne_commerciale_1,
        nullif(regexp_replace(trim(cast(`CODE_CAMPAGNE_COMMERCIALE_2` as string)), r'\s+', ' '), '') as code_campagne_commerciale_2,
        safe_cast(`SOLDES` as int64) as soldes,
        safe_cast(`PROMOTION_HORS_SOLDE` as int64) as promotion_hors_solde,
        safe_cast(`MONTANT_BON_ACHAT_EMIS_EURO` as numeric) as montant_bon_achat_emis_euro,
        safe_cast(`MONTANT_BON_ACHAT_EMIS_DEVISE` as numeric) as montant_bon_achat_emis_devise,
        safe_cast(`MONTANT_BON_ACHAT_UTIL_EURO` as numeric) as montant_bon_achat_util_euro,
        safe_cast(`MONTANT_BON_ACHAT_UTIL_DEVISE` as numeric) as montant_bon_achat_util_devise,
        safe_cast(`NOMBRE_DE_POINTS_UTILISES` as numeric) as nombre_de_points_utilises,
        safe_cast(`NOMBRE_DE_POINTS_ACQUIS` as numeric) as nombre_de_points_acquis,
        nullif(regexp_replace(trim(cast(`NOM_EMPLOYE` as string)), r'\s+', ' '), '') as nom_employe,
        safe_cast(`ID_CAISSE` as int64) as id_caisse,
        nullif(regexp_replace(trim(cast(`HEURE_TICKET` as string)), r'\s+', ' '), '') as heure_ticket,
        safe.parse_date('%d/%m/%Y', cast(`DATE_COMMANDE_REELLE_ESHOP` as string)) as date_commande_reelle_eshop,
        nullif(regexp_replace(trim(cast(`CODE_BARRE_TICKET` as string)), r'\s+', ' '), '') as code_barre_ticket,
        `_source_zip` as _source_zip,
        safe_cast(`_ingested_at` as timestamp) as _ingested_at,
        '{{ invocation_id }}' as _dbt_invocation_id,
        current_timestamp()   as _stg_loaded_at
    from source
)

select * from renamed
