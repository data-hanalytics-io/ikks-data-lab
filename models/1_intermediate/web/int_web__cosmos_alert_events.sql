{{ config(
    materialized = 'ephemeral',
    tags = ['silver', 'intermediate', 'domain:web']
) }}

{# COUCHE SILVER / intermediate
   Déplie `event_history_json` des abonnements Cosmos : 1 ligne par
   événement (subscribed, inStockEmailSent, warnEmailSent,
   expiredEmailSent, comingSoonEmailSent, unsubscribed, expired).
   Sortie utilisée par agg_cosmos_alerts_daily (gold). #}

with subscriptions as (
    select
        subscription_id,
        customer_email_hash,
        sku,
        ref_color,
        model_code,
        color_code,
        size_code,
        locale,
        currency,
        event_history_json
    from {{ ref('stg_cosmos__subscriptions') }}
    where sku is not null
),

events as (
    select
        subscriptions.* except (event_history_json),
        event_position,
        json_value(event, '$.name')                          as event_name,
        safe_cast(json_value(event, '$.date') as timestamp)  as event_at
    from subscriptions,
        unnest(json_query_array(event_history_json, '$.events')) as event with offset as event_position
)

select *
from events
where event_at is not null
