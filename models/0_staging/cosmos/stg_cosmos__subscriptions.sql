{{ config(
    materialized = 'view',
    tags = ['silver', 'staging', 'domain:web', 'source:cosmos']
) }}

{# ------------------------------------------------------------------
   Couche SILVER / staging
   Source bronze : `{{ source('cosmos', 'subscription') }}`
   Règles : types castés (safe_cast), colonnes en snake_case,
            PII hashées (SHA-256), colonnes d'audit conservées.

   Particularités Cosmos (alertes retour en stock ikks.com) :
     - 1 ligne = 1 abonnement email x SKU x locale x devise.
     - Les exports sont empilés : on garde la dernière version de
       chaque `id` (cosmos_ts puis ingest_ts).
     - `productid` = SKU SFCC `MODELE-COULEUR-TAILLE`, identique à
       `fct_sfcc_orders.sku` ; `ref_color` = SKU sans la taille, même
       règle que `fct_sfcc_orders` (l'article peut contenir `-OU`,
       ex. BX40435-OU-49-36).
     - `firstevent` / `lastevent` sont en millisecondes epoch.
     - `numberofclicks` est toujours à 0 et `siteid` toujours
       `IKKS_COM` : non repris.
   ------------------------------------------------------------------ #}

with source as (
    select * from {{ source('cosmos', 'subscription') }}
),

deduplicated as (
    select *
    from source
    qualify row_number() over (
        partition by id
        order by cosmos_ts desc, ingest_ts desc
    ) = 1
),

renamed as (
    select
        nullif(trim(id), '')                                                                   as subscription_id,
        to_hex(sha256(lower(trim(email))))                                                     as customer_email_hash,
        nullif(upper(trim(productid)), '')                                                     as sku,
        regexp_extract(upper(trim(productid)), r'^(.+)-[^-]+$')                                as ref_color,
        split(regexp_replace(upper(trim(productid)), r'-?OU-', '-'), '-')[safe_offset(0)]      as model_code,
        split(regexp_replace(upper(trim(productid)), r'-?OU-', '-'), '-')[safe_offset(1)]      as color_code,
        regexp_extract(upper(trim(productid)), r'-([^-]+)$')                                   as size_code,
        nullif(lower(trim(locale)), '')                                                        as locale,
        nullif(upper(trim(currency)), '')                                                      as currency,
        nullif(lower(trim(status)), '')                                                        as subscription_status,
        safe_cast(enabled as bool)                                                             as is_enabled,
        safe_cast(numberofemailssent as int64)                                                 as emails_sent_count,
        safe_cast(date as timestamp)                                                           as subscribed_at,
        timestamp_millis(safe_cast(firstevent as int64))                                       as first_event_at,
        timestamp_millis(safe_cast(lastevent as int64))                                        as last_event_at,
        eventhistory                                                                           as event_history_json,
        source_file                                                                            as _source_file,
        ingest_ts                                                                              as _ingested_at,
        '{{ invocation_id }}'                                                                  as _dbt_invocation_id,
        current_timestamp()                                                                    as _stg_loaded_at
    from deduplicated
)

select * from renamed
