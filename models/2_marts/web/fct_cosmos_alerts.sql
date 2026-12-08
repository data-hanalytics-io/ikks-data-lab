{{ config(
    materialized = 'table',
    partition_by = {'field': 'first_subscribed_date', 'data_type': 'date', 'granularity': 'month'},
    cluster_by = ['ref_color', 'sku'],
    tags = ['gold', 'mart', 'domain:web', 'kimball:fact']
) }}

{# ------------------------------------------------------------------
   COUCHE GOLD / domaine web - alertes retour en stock Cosmos.

   Grain : 1 ligne par abonnement Cosmos (email x SKU x locale x devise).
   `subscription_key` est le SHA-256 de l'identifiant Cosmos, qui
   contient l'email en clair.

   Statut à la dernière photo Cosmos : `is_active_alert` = alerte en
   attente (`enabled`), aucun email de retour en stock ni d'expiration
   encore envoyé.

   Attributs produit : mêmes colonnes et règles que `fct_sfcc_orders`,
   valeurs actuelles (cf. int_web__cosmos_product_attributes).
   ------------------------------------------------------------------ #}

with subscriptions as (
    select * from {{ ref('stg_cosmos__subscriptions') }}
    where sku is not null
),

events as (
    select * from {{ ref('int_web__cosmos_alert_events') }}
),

product_attributes as (
    select * from {{ ref('int_web__cosmos_product_attributes') }}
),

event_summary as (
    select
        subscription_id,
        min(if(event_name = 'subscribed', event_at, null))           as first_subscribed_at,
        max(if(event_name = 'subscribed', event_at, null))           as last_subscribed_at,
        count(distinct if(event_name = 'subscribed', date(event_at), null)) as subscribed_days,
        min(if(event_name = 'inStockEmailSent', event_at, null))     as first_back_in_stock_email_at,
        countif(event_name = 'inStockEmailSent')                     as back_in_stock_emails_sent,
        countif(event_name = 'comingSoonEmailSent')                  as coming_soon_emails_sent,
        countif(event_name = 'warnEmailSent')                        as expiry_warning_emails_sent,
        countif(event_name = 'expiredEmailSent')                     as expired_emails_sent,
        max(if(event_name = 'unsubscribed', event_at, null))         as unsubscribed_at,
        max(if(event_name = 'expired', event_at, null))              as expired_at,
        max(event_at)                                                as last_event_at
    from events
    group by subscription_id
),

alerts as (
    select
        to_hex(sha256(s.subscription_id))                                       as subscription_key,
        s.customer_email_hash,
        s.locale,
        s.currency,
        s.subscription_status,
        coalesce(s.is_enabled, false)                                           as is_active_alert,
        coalesce(e.first_subscribed_at, s.first_event_at)                       as first_subscribed_at,
        date(coalesce(e.first_subscribed_at, s.first_event_at))                 as first_subscribed_date,
        coalesce(e.last_subscribed_at, s.subscribed_at)                         as last_subscribed_at,
        coalesce(e.subscribed_days, 0)                                          as subscribed_days,
        e.first_back_in_stock_email_at,
        date_diff(
            date(e.first_back_in_stock_email_at),
            date(coalesce(e.first_subscribed_at, s.first_event_at)),
            day
        )                                                                       as days_to_back_in_stock,
        coalesce(e.back_in_stock_emails_sent, 0)                                as back_in_stock_emails_sent,
        coalesce(e.coming_soon_emails_sent, 0)                                  as coming_soon_emails_sent,
        coalesce(e.expiry_warning_emails_sent, 0)                               as expiry_warning_emails_sent,
        coalesce(e.expired_emails_sent, 0)                                      as expired_emails_sent,
        s.emails_sent_count,
        e.unsubscribed_at,
        e.expired_at,
        coalesce(e.last_event_at, s.last_event_at)                              as last_event_at,
        s._ingested_at                                                          as cosmos_snapshot_at,
        p.*
    from subscriptions as s
    left join event_summary as e
        on s.subscription_id = e.subscription_id
    left join product_attributes as p
        on s.sku = p.sku
)

select
    *,
    current_timestamp() as _mart_built_at
from alerts
