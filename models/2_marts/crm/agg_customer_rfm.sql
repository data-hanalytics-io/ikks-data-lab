{{ config(
    materialized = 'table',
    cluster_by = ['rfm_segment'],
    tags = ['gold', 'mart', 'domain:crm', 'aggregation', 'customer_analytics']
) }}

{# ------------------------------------------------------------------
   COUCHE GOLD / domaine crm - segmentation RFM 5x5.

   Grain : 1 ligne par `customer_key`.

   RFM = Recency, Frequency, Monetary :
     - R_score : NTILE(5) sur days_since_last_order ASC (5 = très récent)
     - F_score : NTILE(5) sur orders_last_12m DESC      (5 = très fréquent)
     - M_score : NTILE(5) sur revenue_last_12m_eur DESC (5 = gros panier)

   Le segment final suit la grille standard RFM (cf. https://docs.google.com/...
   ou Kumar & Reinartz "Customer Relationship Management") :

     Champions   = 555, 554, 545, 544
     Loyal       = R 4-5, F 4-5, M 3-5
     Potential   = R 5, F 1-3, M 1-3
     New         = R 5, F 1, M 1-2
     Promising   = R 4, F 1, M 1-2
     Need Att.   = R 3, F 3-5, M 3-5
     About-to-sleep = R 2-3, F 1-2, M 1-3
     At Risk     = R 1-2, F 4-5, M 4-5
     Cannot Lose = R 1, F 5, M 5
     Hibernating = R 1-2, F 1-2, M 1-2
     Lost        = R 1, F 1, M 1
   ------------------------------------------------------------------ #}

with base as (
    select
        customer_key,
        days_since_last_order,
        orders_last_12m,
        revenue_last_12m_eur,
        total_revenue_eur,
        total_orders,
        avg_basket_value_eur,
        is_churned,
        country,
        city,
        postal_code,
        marketing_optin_status
    from {{ ref('fct_customer_metrics') }}
    where total_orders > 0
),

scored as (
    select
        *,
        -- R : plus c'est récent, plus le score est haut (5 = très récent)
        ntile(5) over (order by days_since_last_order desc) as r_score_inverted,
        -- F : plus c'est fréquent, plus le score est haut
        ntile(5) over (order by orders_last_12m asc) as f_score,
        -- M : plus le CA est gros, plus le score est haut
        ntile(5) over (order by revenue_last_12m_eur asc) as m_score
    from base
),

rfm as (
    select
        customer_key,
        days_since_last_order,
        orders_last_12m,
        revenue_last_12m_eur,
        total_revenue_eur,
        total_orders,
        avg_basket_value_eur,
        is_churned,
        country,
        city,
        postal_code,
        marketing_optin_status,
        -- NTILE order desc = haut score = mauvaise récence -> inverser
        -- En fait `r_score_inverted` = NTILE sur DESC days -> 5 = max days = mauvais.
        -- Pour aligner avec convention (5 = très récent), inverser :
        6 - r_score_inverted as r_score,
        f_score,
        m_score
    from scored
),

with_segment as (
    select
        *,
        cast(r_score as string) || cast(f_score as string) || cast(m_score as string) as rfm_cell,
        case
            -- Champions : achète souvent, beaucoup, récemment
            when r_score >= 4 and f_score >= 4 and m_score >= 4 then 'CHAMPIONS'
            -- Loyal customers : fréquence + monétaire haut, récence moyenne+
            when r_score >= 3 and f_score >= 4 and m_score >= 3 then 'LOYAL'
            -- Potential loyalists : récents avec fréquence/monétaire moyen
            when r_score >= 4 and f_score >= 2 and m_score >= 2 then 'POTENTIAL_LOYAL'
            -- New customers : très récents mais peu d'historique
            when r_score = 5 and f_score = 1 then 'NEW'
            -- Promising : récents avec un peu d'historique
            when r_score = 4 and f_score <= 2 then 'PROMISING'
            -- Need attention : moyen partout, à réactiver
            when r_score = 3 and f_score >= 3 and m_score >= 3 then 'NEED_ATTENTION'
            -- About to sleep : récence faible, fréquence moyenne
            when r_score in (2, 3) and f_score <= 2 then 'ABOUT_TO_SLEEP'
            -- At risk : ne reviennent plus mais étaient fréquents/gros
            when r_score <= 2 and f_score >= 3 and m_score >= 3 then 'AT_RISK'
            -- Cannot lose them : top historique mais inactifs
            when r_score = 1 and f_score >= 4 and m_score >= 4 then 'CANNOT_LOSE'
            -- Hibernating : tous bas
            when r_score <= 2 and f_score <= 2 and m_score <= 2 then 'HIBERNATING'
            -- Lost : R=1, F=1, M=1
            when r_score = 1 and f_score = 1 then 'LOST'
            else 'OTHER'
        end as rfm_segment
    from rfm
)

select
    *,
    current_timestamp() as agg_built_at
from with_segment
