{{ config(
    materialized = 'table',
    cluster_by = ['vip_tier'],
    tags = ['gold', 'mart', 'domain:crm', 'aggregation', 'customer_analytics']
) }}

{# ------------------------------------------------------------------
   COUCHE GOLD / domaine crm - identification VIP + concentration géo.

   Grain : 1 ligne par `customer_key`.

   VIP tiers (basés sur les percentiles CA YTD) :
     - VIP_PLATINUM : top 5%   (var vip_platinum_percentile)
     - VIP_GOLD     : top 5-15%
     - VIP_SILVER   : top 15-30%
     - REGULAR      : 30-100%

   Joint avec dim_stores pour la zone géographique du store préféré
   (pour analyser la concentration géographique VIP en aval).
   ------------------------------------------------------------------ #}

with metrics as (
    select
        customer_key,
        preferred_store_key,
        revenue_ytd_eur,
        total_revenue_eur,
        total_orders,
        orders_ytd,
        avg_basket_value_eur,
        days_since_last_order,
        country as customer_country,
        city as customer_city,
        postal_code,
        department,
        is_churned,
        marketing_optin_status
    from {{ ref('fct_customer_metrics') }}
    where revenue_ytd_eur > 0
),

percentiled as (
    select
        *,
        percent_rank() over (order by revenue_ytd_eur desc) as revenue_percentile_inv
        -- percent_rank gives 0 to 1 where 0 = top. So <= 0.05 = top 5%
    from metrics
),

tiered as (
    select
        *,
        case
            when revenue_percentile_inv <= {{ var('vip_platinum_percentile') }} then 'VIP_PLATINUM'
            when revenue_percentile_inv <= {{ var('vip_gold_percentile') }}     then 'VIP_GOLD'
            when revenue_percentile_inv <= {{ var('vip_silver_percentile') }}   then 'VIP_SILVER'
            else                                                                     'REGULAR'
        end as vip_tier
    from percentiled
),

with_geo as (
    select
        t.*,
        s.banner as preferred_store_banner,
        s.city as preferred_store_city,
        s.region as preferred_store_region,
        s.macro_region as preferred_store_macro_region,
        s.country as preferred_store_country,
        s.sales_channel as preferred_channel
    from tiered t
    left join {{ ref('dim_stores') }} s
        on t.preferred_store_key = s.store_key
)

select
    *,
    -- Indicateur synthétique VIP (true pour les 3 tiers VIP)
    vip_tier != 'REGULAR' as is_vip,
    current_timestamp() as agg_built_at
from with_geo
