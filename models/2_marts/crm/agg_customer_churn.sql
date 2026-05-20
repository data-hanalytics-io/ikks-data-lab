{{ config(
    materialized = 'table',
    cluster_by = ['churn_status'],
    tags = ['gold', 'mart', 'domain:crm', 'aggregation', 'customer_analytics']
) }}

{# ------------------------------------------------------------------
   COUCHE GOLD / domaine crm - statut churn + score de risque.

   Grain : 1 ligne par `customer_key`.

   Définition du churn (var configurable) :
     - CHURNED      = jamais d'achat depuis var('churn_window_days')
     - AT_RISK      = entre 0.5*window et window jours sans achat
     - ACTIVE       = achat dans les <0.5*window derniers jours

   Score de risque (heuristique 0-100, plus haut = plus risqué) :
     Combine : récence (40%), baisse de fréquence vs historique (30%),
     RFM segment (30%).

   La prédiction probabiliste réelle est dans
   `ml_features_churn` + `ml_model_churn_classifier` (BQML LOGISTIC_REG).
   ------------------------------------------------------------------ #}

{% set window = var('churn_window_days') %}
{% set at_risk_threshold = (window / 2) | int %}

with base as (
    select
        m.customer_key,
        m.days_since_last_order,
        m.last_order_date,
        m.first_order_date,
        m.customer_lifespan_days,
        m.total_orders,
        m.orders_last_12m,
        m.total_revenue_eur,
        m.revenue_last_12m_eur,
        m.is_churned,
        r.r_score,
        r.f_score,
        r.m_score,
        r.rfm_segment,
        v.vip_tier
    from {{ ref('fct_customer_metrics') }} m
    left join {{ ref('agg_customer_rfm') }} r using (customer_key)
    left join {{ ref('agg_customer_vip') }} v using (customer_key)
    where m.total_orders > 0
),

scored as (
    select
        *,
        case
            when days_since_last_order > {{ window }} then 'CHURNED'
            when days_since_last_order > {{ at_risk_threshold }} then 'AT_RISK'
            else 'ACTIVE'
        end as churn_status,

        -- Score de risque heuristique 0-100
        -- (à comparer plus tard avec le score probabiliste BQML)
        round(
            -- Composante récence (40 pts max)
            least(days_since_last_order * 40.0 / {{ window }}, 40.0)
            -- Composante RFM (30 pts max - r_score bas = risqué)
            + (case when r_score = 1 then 30
                    when r_score = 2 then 22
                    when r_score = 3 then 14
                    when r_score = 4 then 6
                    else 0 end)
            -- Composante baisse d'activité (30 pts max)
            -- Si orders_last_12m / customer_lifespan_y bien < frequency historique
            + case
                when orders_last_12m = 0 and total_orders > 0 then 30
                when orders_last_12m < total_orders / 4.0 then 15
                else 0
            end
        , 1) as churn_risk_score
    from base
)

select
    *,
    -- Bucket simple
    case
        when churn_risk_score >= 70 then 'HIGH'
        when churn_risk_score >= 40 then 'MEDIUM'
        else 'LOW'
    end as churn_risk_bucket,
    current_timestamp() as agg_built_at
from scored
