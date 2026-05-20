{{ config(
    materialized = 'table',
    cluster_by = ['customer_key'],
    tags = ['gold', 'mart', 'domain:crm', 'kimball:fact', 'customer_analytics']
) }}

{# ------------------------------------------------------------------
   COUCHE GOLD / domaine crm - Customer Lifetime Value.

   Grain : 1 ligne par `customer_key`.

   Approche déterministe (pas BG/NBD pour rester transparent en SQL) :

     historical_cltv_eur  = somme historique des montants payés (= total_revenue_eur)
     avg_order_value      = total_revenue / total_orders
     purchase_frequency   = total_orders / max(customer_lifespan_days/365, 1)
     estimated_lifespan_y = retail mode_paris-cap ~ 3 ans (var configurable plus tard)
     predicted_cltv_eur   = avg_order_value * purchase_frequency * estimated_lifespan_y

   Note : pour un CLTV bayésien (BG/NBD + Gamma-Gamma), passer par BQML
   ou un notebook Vertex. Ici on reste sur du déterministe lisible.
   ------------------------------------------------------------------ #}

{% set estimated_lifespan_years = 3 %}

with base as (
    select
        m.customer_key,
        m.total_revenue_eur               as historical_cltv_eur,
        m.total_orders,
        m.customer_lifespan_days,
        m.avg_basket_value_eur,
        m.order_frequency_per_year,
        m.days_since_last_order,
        m.is_churned,
        m.country,
        m.city,
        m.postal_code,
        v.vip_tier,
        r.rfm_segment,
        r.r_score,
        r.f_score,
        r.m_score
    from {{ ref('fct_customer_metrics') }} m
    left join {{ ref('agg_customer_vip') }} v using (customer_key)
    left join {{ ref('agg_customer_rfm') }} r using (customer_key)
    where m.total_revenue_eur > 0
),

computed as (
    select
        *,
        -- Multiplicateur d'horizon : si le client est déjà churné, on
        -- réduit l'horizon estimé d'autant
        case
            when is_churned then 0.2  -- presque tout le CLTV potentiel perdu
            when vip_tier = 'VIP_PLATINUM' then 1.5  -- VIP ont une lifespan plus longue
            when vip_tier = 'VIP_GOLD' then 1.2
            else 1.0
        end as lifespan_multiplier,

        {{ estimated_lifespan_years }} as base_lifespan_years
    from base
)

select
    *,
    base_lifespan_years * lifespan_multiplier as adjusted_lifespan_years,

    -- CLTV prédit = panier moyen * fréquence annuelle * lifespan ajustée
    avg_basket_value_eur
        * coalesce(order_frequency_per_year, 0)
        * base_lifespan_years
        * lifespan_multiplier as predicted_cltv_eur,

    -- CLTV "global" = historique + futur prédit (utile pour scoring marketing)
    coalesce(historical_cltv_eur, 0)
        + (avg_basket_value_eur
            * coalesce(order_frequency_per_year, 0)
            * base_lifespan_years
            * lifespan_multiplier) as total_cltv_eur,

    current_timestamp() as fct_built_at
from computed
