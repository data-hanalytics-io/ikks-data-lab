{{ config(
    materialized = 'table',
    cluster_by = ['abc_class'],
    tags = ['gold', 'mart', 'domain:retail', 'aggregation', 'product_analytics']
) }}

{# ------------------------------------------------------------------
   COUCHE GOLD / domaine retail - segmentation ABC produit (Pareto).

   Grain : 1 ligne par `product_key`.

   Pour chaque produit, calcule sur la fenêtre YTD
   (depuis `var('analysis_start_date')` = 2025-01-01) :
     - rang CA (`revenue_rank`)
     - % cumulé du CA (`cumulative_revenue_pct`)
     - classe ABC :
         A = produits qui composent 80% du CA cumulé
         B = produits qui composent les 15% suivants (80-95%)
         C = queue : 5% restants (95-100%)

   Permet de répondre directement à la question "20% des produits
   font-ils 80% du CA ?" (cf. `is_pareto_validated` exposé).

   Source unique : fct_product_performance (déjà agrégé par produit).
   ------------------------------------------------------------------ #}

with product_revenue as (
    select
        product_key,
        revenue_incl_tax_ytd_eur as revenue_ytd_eur,
        units_sold_ytd,
        brand,
        family,
        gender_target,
        season,
        product_name
    from {{ ref('fct_product_performance') }}
    where revenue_incl_tax_ytd_eur > 0  -- exclut les produits sans vente YTD
),

ranked as (
    select
        product_key,
        product_name,
        brand,
        family,
        gender_target,
        season,
        revenue_ytd_eur,
        units_sold_ytd,
        row_number() over (order by revenue_ytd_eur desc, product_key) as revenue_rank,
        sum(revenue_ytd_eur) over () as total_revenue_ytd_eur,
        sum(revenue_ytd_eur) over (
            order by revenue_ytd_eur desc, product_key
            rows between unbounded preceding and current row
        ) as cumulative_revenue_eur,
        count(*) over () as total_products
    from product_revenue
),

classified as (
    select
        *,
        safe_divide(cumulative_revenue_eur, total_revenue_ytd_eur) as cumulative_revenue_pct,
        safe_divide(revenue_rank, total_products) as product_rank_pct,
        case
            when safe_divide(cumulative_revenue_eur, total_revenue_ytd_eur) <= 0.80 then 'A'
            when safe_divide(cumulative_revenue_eur, total_revenue_ytd_eur) <= 0.95 then 'B'
            else                                                                         'C'
        end as abc_class
    from ranked
),

-- Petit indicateur Pareto exposé sur chaque ligne (constant par run)
pareto_check as (
    select
        countif(abc_class = 'A') as products_in_class_a,
        safe_divide(countif(abc_class = 'A'), count(*)) as pct_products_to_80
    from classified
)

select
    c.product_key,
    c.product_name,
    c.brand,
    c.family,
    c.gender_target,
    c.season,
    c.revenue_ytd_eur,
    c.units_sold_ytd,
    c.revenue_rank,
    c.total_products,
    c.cumulative_revenue_eur,
    c.total_revenue_ytd_eur,
    c.cumulative_revenue_pct,
    c.product_rank_pct,
    c.abc_class,
    p.products_in_class_a,
    p.pct_products_to_80,
    -- Vrai si la loi 80/20 est validée (Pareto idéal : <= 20% des produits font 80% du CA)
    p.pct_products_to_80 <= 0.20 as is_pareto_validated,
    current_timestamp() as agg_built_at
from classified c
cross join pareto_check p
