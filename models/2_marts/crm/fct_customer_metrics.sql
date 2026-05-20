{{ config(
    materialized = 'table',
    cluster_by = ['customer_key'],
    tags = ['gold', 'mart', 'domain:crm', 'kimball:fact', 'customer_analytics']
) }}

{# ------------------------------------------------------------------
   COUCHE GOLD / domaine crm - métriques client agrégées.

   Grain : 1 ligne par `customer_key`.

   Base de toutes les segmentations clients en aval :
     - agg_customer_rfm   (segmentation RFM 5x5)
     - agg_customer_abc   (Pareto 80/20)
     - agg_customer_vip   (VIP_PLATINUM / GOLD / SILVER)
     - agg_customer_churn (statut churn + score)
     - fct_customer_cltv  (CLTV historique + estimé)

   Exclut les tickets anonymes (customer_key IS NULL).
   Filtres :
     - sale_date IS NOT NULL (sinon recency/frequency invalides)
     - revenue > 0 (exclut retours pures et tickets vides)
   ------------------------------------------------------------------ #}

with sales as (
    select
        customer_key,
        store_key,
        sale_date,
        source_ticket_id,
        net_amount_incl_tax_eur,
        sold_quantity,
        returned_quantity,
        line_count
    from {{ ref('fct_sales') }}
    where customer_key is not null
      and sale_date is not null
),

sales_lines_per_customer as (
    select
        customer_key,
        count(distinct product_key) as distinct_products_purchased
    from {{ ref('fct_sales_lines') }}
    where customer_key is not null
      and product_key is not null
    group by customer_key
),

aggregated as (
    select
        s.customer_key,

        -- Cycle de vie client
        min(s.sale_date)                                          as first_order_date,
        max(s.sale_date)                                          as last_order_date,
        date_diff(current_date(), min(s.sale_date), day)          as customer_age_days,
        date_diff(current_date(), max(s.sale_date), day)          as days_since_last_order,
        date_diff(max(s.sale_date), min(s.sale_date), day) + 1    as customer_lifespan_days,

        -- Volumes (all-time + YTD)
        count(distinct s.source_ticket_id)                        as total_orders,
        count(distinct case when s.sale_date >= date('{{ var("analysis_start_date") }}')
                            then s.source_ticket_id end)          as orders_ytd,

        sum(s.net_amount_incl_tax_eur)                            as total_revenue_eur,
        sum(case when s.sale_date >= date('{{ var("analysis_start_date") }}')
                 then s.net_amount_incl_tax_eur else 0 end)       as revenue_ytd_eur,

        sum(s.sold_quantity)                                      as total_units_purchased,
        sum(s.returned_quantity)                                  as total_units_returned,
        sum(s.line_count)                                         as total_lines,

        -- Diversité
        count(distinct s.store_key)                               as distinct_stores_visited,
        approx_top_count(s.store_key, 1)[safe_offset(0)].value    as preferred_store_key,

        -- Récence relative pour RFM downstream
        count(distinct case when s.sale_date >= date_sub(current_date(), interval 12 month)
                            then s.source_ticket_id end)          as orders_last_12m,
        sum(case when s.sale_date >= date_sub(current_date(), interval 12 month)
                 then s.net_amount_incl_tax_eur else 0 end)       as revenue_last_12m_eur

    from sales s
    group by s.customer_key
),

with_derived as (
    select
        a.*,
        l.distinct_products_purchased,

        -- Panier moyen
        safe_divide(a.total_revenue_eur, nullif(a.total_orders, 0)) as avg_basket_value_eur,
        safe_divide(a.total_units_purchased, nullif(a.total_orders, 0)) as avg_basket_units,

        -- Fréquence d'achat (commandes par an)
        safe_divide(a.total_orders * 365.0, nullif(a.customer_lifespan_days, 0)) as order_frequency_per_year,

        -- Taux de retour client
        safe_divide(a.total_units_returned, nullif(a.total_units_purchased, 0)) as customer_return_rate,

        -- Flag churné (cf. var churn_window_days)
        a.days_since_last_order > {{ var('churn_window_days') }} as is_churned

    from aggregated a
    left join sales_lines_per_customer l using (customer_key)
)

select
    wd.*,
    c.dotsoft_customer_id,
    c.marketing_optin_status,
    c.country,
    c.postal_code,
    c.city,
    c.department,
    c.language_code,
    c.age_years,
    c.civilite_court,
    c.segment as dotsoft_segment,
    c.first_seen_date,
    current_timestamp() as fct_built_at
from with_derived wd
left join {{ ref('dim_customers') }} c using (customer_key)
