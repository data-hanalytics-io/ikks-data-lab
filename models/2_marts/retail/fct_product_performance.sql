{{ config(
    materialized = 'table',
    cluster_by = ['product_key'],
    tags = ['gold', 'mart', 'domain:retail', 'kimball:fact', 'product_analytics']
) }}

{# ------------------------------------------------------------------
   COUCHE GOLD / domaine retail - fait de performance produit.

   Grain : 1 ligne par `product_key`.

   Agrégats sur 3 fenêtres :
     - YTD     : depuis var('analysis_start_date') (2025-01-01)
     - 12 mois glissants : last 365 days
     - 30 jours glissants : last 30 days (vélocité courte)
     - Cycle de vie     : depuis le 1er achat (= sale_date min)

   Permet ensuite :
     - agg_product_abc (Pareto 80/20)
     - segmentation vélocité (FAST / MEDIUM / SLOW / DEAD)
     - features ML stock_turnover
   ------------------------------------------------------------------ #}

with sales_lines as (
    select
        product_key,
        sale_date,
        customer_key,
        store_key,
        sold_quantity,
        returned_quantity,
        net_quantity,
        net_amount_incl_tax_eur,
        net_amount_excl_tax_eur,
        discount_incl_tax_eur,
        customer_margin
    from {{ ref('fct_sales_lines') }}
    where product_key is not null
      and sale_date is not null
),

aggregated as (
    select
        product_key,

        -- Cycle de vie
        min(sale_date) as first_sale_date,
        max(sale_date) as last_sale_date,
        date_diff(current_date(), min(sale_date), day) + 1 as days_listed,
        date_diff(current_date(), max(sale_date), day)     as days_since_last_sale,
        count(distinct sale_date)                          as active_sale_days,

        -- All-time
        sum(sold_quantity)                                 as total_units_sold,
        sum(returned_quantity)                             as total_units_returned,
        sum(net_quantity)                                  as total_net_units,
        sum(net_amount_incl_tax_eur)                       as total_revenue_incl_tax_eur,
        sum(net_amount_excl_tax_eur)                       as total_revenue_excl_tax_eur,
        sum(discount_incl_tax_eur)                         as total_discount_eur,
        sum(customer_margin)                               as total_margin_eur,

        count(distinct customer_key)                       as total_distinct_customers,
        count(distinct store_key)                          as total_distinct_stores,

        -- YTD (depuis var analysis_start_date)
        sum(case when sale_date >= date('{{ var("analysis_start_date") }}')
                 then sold_quantity else 0 end)            as units_sold_ytd,
        sum(case when sale_date >= date('{{ var("analysis_start_date") }}')
                 then net_amount_incl_tax_eur else 0 end)  as revenue_incl_tax_ytd_eur,
        sum(case when sale_date >= date('{{ var("analysis_start_date") }}')
                 then net_amount_excl_tax_eur else 0 end)  as revenue_excl_tax_ytd_eur,
        sum(case when sale_date >= date('{{ var("analysis_start_date") }}')
                 then customer_margin else 0 end)          as margin_ytd_eur,
        count(distinct case when sale_date >= date('{{ var("analysis_start_date") }}')
                            then customer_key end)         as distinct_customers_ytd,

        -- 12 mois glissants
        sum(case when sale_date >= date_sub(current_date(), interval 12 month)
                 then sold_quantity else 0 end)            as units_sold_12m,
        sum(case when sale_date >= date_sub(current_date(), interval 12 month)
                 then net_amount_incl_tax_eur else 0 end)  as revenue_incl_tax_12m_eur,

        -- 30 jours glissants (vélocité courte)
        sum(case when sale_date >= date_sub(current_date(), interval 30 day)
                 then sold_quantity else 0 end)            as units_sold_30d,
        sum(case when sale_date >= date_sub(current_date(), interval 30 day)
                 then net_amount_incl_tax_eur else 0 end)  as revenue_incl_tax_30d_eur,

        -- 90 jours glissants (= horizon BQML forecast)
        sum(case when sale_date >= date_sub(current_date(), interval 90 day)
                 then sold_quantity else 0 end)            as units_sold_90d

    from sales_lines
    group by product_key
),

with_metrics as (
    select
        a.*,
        -- Vélocité (unités par jour actif et par jour calendaire)
        safe_divide(a.units_sold_30d, 30.0)                          as velocity_units_per_day_30d,
        safe_divide(a.units_sold_90d, 90.0)                          as velocity_units_per_day_90d,
        safe_divide(a.units_sold_12m, 365.0)                         as velocity_units_per_day_12m,
        safe_divide(a.total_units_sold, nullif(a.days_listed, 0))    as velocity_units_per_day_lifetime,
        safe_divide(a.total_units_sold, nullif(a.active_sale_days, 0)) as units_per_active_day,

        -- Taux de retour
        safe_divide(a.total_units_returned, nullif(a.total_units_sold, 0)) as return_rate_lifetime,

        -- Panier moyen produit (ticket avec ce produit)
        safe_divide(a.total_revenue_incl_tax_eur, nullif(a.total_net_units, 0)) as avg_unit_price_eur,

        -- Taux de marge (margin / revenue HT)
        safe_divide(a.total_margin_eur, nullif(a.total_revenue_excl_tax_eur, 0)) as margin_rate
    from aggregated a
),

velocity_segmented as (
    select
        *,
        -- Classification vélocité (sur les 90 derniers jours)
        case
            when days_since_last_sale > 180                          then 'DEAD'
            when velocity_units_per_day_90d >= 1.0                   then 'FAST'
            when velocity_units_per_day_90d >= 0.1                   then 'MEDIUM'
            else                                                          'SLOW'
        end as velocity_class
    from with_metrics
)

select
    vs.*,
    p.brand,
    p.family,
    p.gender_target,
    p.season,
    p.product_name,
    current_timestamp() as fct_built_at
from velocity_segmented vs
left join {{ ref('dim_products') }} p using (product_key)
