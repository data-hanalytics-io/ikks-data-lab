{{ config(
    materialized = 'table',
    cluster_by = ['abc_class'],
    tags = ['gold', 'mart', 'domain:crm', 'aggregation', 'customer_analytics']
) }}

{# ------------------------------------------------------------------
   COUCHE GOLD / domaine crm - segmentation ABC client (Pareto).

   Grain : 1 ligne par `customer_key`.

   Symétrique de `agg_product_abc` :
     A = clients qui composent 80% du CA YTD
     B = clients qui composent les 15% suivants (80-95%)
     C = queue : 5% restants (95-100%)

   Permet de vérifier "20% des clients = 80% du CA ?"
   ------------------------------------------------------------------ #}

with customer_revenue as (
    select
        customer_key,
        revenue_ytd_eur,
        total_orders,
        orders_ytd,
        country,
        city,
        postal_code,
        marketing_optin_status
    from {{ ref('fct_customer_metrics') }}
    where revenue_ytd_eur > 0
),

ranked as (
    select
        *,
        row_number() over (order by revenue_ytd_eur desc, customer_key) as revenue_rank,
        sum(revenue_ytd_eur) over () as total_revenue_ytd_eur,
        sum(revenue_ytd_eur) over (
            order by revenue_ytd_eur desc, customer_key
            rows between unbounded preceding and current row
        ) as cumulative_revenue_eur,
        count(*) over () as total_customers
    from customer_revenue
),

classified as (
    select
        *,
        safe_divide(cumulative_revenue_eur, total_revenue_ytd_eur) as cumulative_revenue_pct,
        safe_divide(revenue_rank, total_customers) as customer_rank_pct,
        case
            when safe_divide(cumulative_revenue_eur, total_revenue_ytd_eur) <= 0.80 then 'A'
            when safe_divide(cumulative_revenue_eur, total_revenue_ytd_eur) <= 0.95 then 'B'
            else                                                                         'C'
        end as abc_class
    from ranked
),

pareto_check as (
    select
        countif(abc_class = 'A') as customers_in_class_a,
        safe_divide(countif(abc_class = 'A'), count(*)) as pct_customers_to_80
    from classified
)

select
    c.customer_key,
    c.country,
    c.city,
    c.postal_code,
    c.marketing_optin_status,
    c.revenue_ytd_eur,
    c.orders_ytd,
    c.total_orders,
    c.revenue_rank,
    c.total_customers,
    c.cumulative_revenue_eur,
    c.total_revenue_ytd_eur,
    c.cumulative_revenue_pct,
    c.customer_rank_pct,
    c.abc_class,
    p.customers_in_class_a,
    p.pct_customers_to_80,
    p.pct_customers_to_80 <= 0.20 as is_pareto_validated,
    current_timestamp() as agg_built_at
from classified c
cross join pareto_check p
