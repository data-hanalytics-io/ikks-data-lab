{{ config(
    materialized = 'view',
    tags = ['silver', 'staging', 'domain:crm', 'source:numberly', 'pii']
) }}

{# ------------------------------------------------------------------
   Couche SILVER / staging
   Source bronze : `{{ source('numberly', 'reactions') }}`
   Règles : types castés (safe_cast), colonnes en snake_case,
            PII hashées (SHA-256), colonnes d'audit conservées.

   Particularités :
   - `contact` est PII (email ou MSISDN selon canal_envoi) -> hash SHA-256.
   - La source ne porte PAS de colonne `_ingested_at` (export GCS).
     On utilise `date_reaction` comme proxy (la table est event-sourced :
     une ligne = un événement à un instant T, donc la date de l'événement
     est aussi sa date de disponibilité dans le data lake).
   - Pas de PK simple (cf. _numberly__sources.yml). On préserve toutes
     les lignes ; la dedupe se fait downstream (fct_marketing_engagement).
   ------------------------------------------------------------------ #}

with source as (
    select * from {{ source('numberly', 'reactions') }}
),

renamed as (
    select
        safe_cast(id_marque as int64)                                                                                  as id_marque,
        nullif(regexp_replace(trim(cast(marque as string)), r'\s+', ' '), '')                                          as marque,
        lower(nullif(regexp_replace(trim(cast(canal_envoi as string)), r'\s+', ' '), ''))                              as canal_envoi,
        to_hex(sha256(lower(trim(cast(contact as string)))))                                                           as contact_hash,
        safe_cast(id_campagne as int64)                                                                                as id_campagne,
        safe_cast(id_client as int64)                                                                                  as id_client,
        safe_cast(id_envoi as int64)                                                                                   as id_envoi,
        nullif(regexp_replace(trim(cast(type_reaction as string)), r'\s+', ' '), '')                                   as type_reaction,
        safe_cast(date_reaction as timestamp)                                                                          as date_reaction,
        nullif(regexp_replace(trim(cast(pays_appartenance as string)), r'\s+', ' '), '')                               as pays_appartenance,
        nullif(regexp_replace(trim(cast(langue_communication as string)), r'\s+', ' '), '')                            as langue_communication,
        safe_cast(date_reaction as timestamp)                                                                          as _ingested_at,
        '{{ invocation_id }}'                                                                                          as _dbt_invocation_id,
        current_timestamp()                                                                                            as _stg_loaded_at
    from source
)

select * from renamed
