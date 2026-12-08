{{ config(
    materialized = 'table',
    partition_by = {'field': 'alert_date', 'data_type': 'date', 'granularity': 'day'},
    cluster_by = ['ref_color', 'sku'],
    tags = ['gold', 'mart', 'domain:web', 'kimball:aggregate']
) }}

{# ------------------------------------------------------------------
   COUCHE GOLD / domaine web - volumes d'alertes retour en stock.

   Grain : 1 ligne par `sku` x `alert_date`.
   `alert_date` est la date UTC de l'événement, comme
   `fct_sfcc_orders.order_date`.

   Métriques de flux (sommables sur toute période) :
     Une même inscription peut porter plusieurs `subscribed` le même
     jour (doubles clics) : `alerts` compte les inscriptions distinctes
     du jour, `alerts_new` seulement leur toute première inscription.

   Métrique de stock (`active_alerts`) :
     Alertes en attente à la dernière photo Cosmos, portées UNIQUEMENT
     par la ligne `alert_date` = veille de cette photo
     (`is_active_alerts_snapshot`). NULL sur les autres lignes.
     La somme reste juste sur toute période qui contient cette date,
     y compris en remontant plusieurs tailles au niveau RC.

   Attributs produit : mêmes colonnes et règles que `fct_sfcc_orders`,
   valeurs actuelles (cf. int_web__cosmos_product_attributes).
   ------------------------------------------------------------------ #}

with events as (
    select * from {{ ref('int_web__cosmos_alert_events') }}
),

subscriptions as (
    select * from {{ ref('stg_cosmos__subscriptions') }}
    where sku is not null
),

product_attributes as (
    select * from {{ ref('int_web__cosmos_product_attributes') }}
),

first_subscription as (
    select
        subscription_id,
        min(event_at) as first_subscribed_at
    from events
    where event_name = 'subscribed'
    group by subscription_id
),

daily_events as (
    select
        date(events.event_at)                                                                         as alert_date,
        events.sku,
        count(distinct if(events.event_name = 'subscribed', events.subscription_id, null))            as alerts,
        count(distinct if(events.event_name = 'subscribed'
                          and events.event_at = first_subscription.first_subscribed_at,
                          events.subscription_id, null))                                              as alerts_new,
        count(distinct if(events.event_name = 'subscribed', events.customer_email_hash, null))        as alert_customers,
        countif(events.event_name = 'inStockEmailSent')                                               as back_in_stock_emails_sent,
        countif(events.event_name = 'comingSoonEmailSent')                                            as coming_soon_emails_sent,
        countif(events.event_name = 'warnEmailSent')                                                  as expiry_warning_emails_sent,
        countif(events.event_name = 'expiredEmailSent')                                               as expired_emails_sent,
        countif(events.event_name = 'unsubscribed')                                                   as alerts_unsubscribed,
        countif(events.event_name = 'expired')                                                        as alerts_expired
    from events
    left join first_subscription
        on events.subscription_id = first_subscription.subscription_id
    group by alert_date, events.sku
),

active_alerts as (
    select
        (select date_sub(date(max(_ingested_at)), interval 1 day) from subscriptions) as alert_date,
        sku,
        countif(is_enabled)                                                          as active_alerts
    from subscriptions
    group by sku
),

daily as (
    select
        coalesce(e.alert_date, a.alert_date)                 as alert_date,
        coalesce(e.sku, a.sku)                               as sku,
        coalesce(e.alerts, 0)                                as alerts,
        coalesce(e.alerts_new, 0)                            as alerts_new,
        coalesce(e.alert_customers, 0)                       as alert_customers,
        coalesce(e.back_in_stock_emails_sent, 0)             as back_in_stock_emails_sent,
        coalesce(e.coming_soon_emails_sent, 0)               as coming_soon_emails_sent,
        coalesce(e.expiry_warning_emails_sent, 0)            as expiry_warning_emails_sent,
        coalesce(e.expired_emails_sent, 0)                   as expired_emails_sent,
        coalesce(e.alerts_unsubscribed, 0)                   as alerts_unsubscribed,
        coalesce(e.alerts_expired, 0)                        as alerts_expired,
        a.active_alerts,
        a.sku is not null                                    as is_active_alerts_snapshot
    from daily_events as e
    full outer join active_alerts as a
        on e.alert_date = a.alert_date
        and e.sku = a.sku
)

select
    daily.alert_date,
    daily.* except (alert_date, sku),
    product_attributes.*,
    current_timestamp() as _mart_built_at
from daily
left join product_attributes
    on daily.sku = product_attributes.sku
