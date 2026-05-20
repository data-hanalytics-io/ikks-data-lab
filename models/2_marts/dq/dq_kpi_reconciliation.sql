{{ config(
    materialized = 'table',
    tags = ['gold', 'mart', 'domain:dq', 'data_quality', 'kpi_reconciliation']
) }}

{# ------------------------------------------------------------------
   COUCHE GOLD / domaine DQ - réconciliation KPI cross-marts.

   Objectif : pour chaque KPI canonique (CA, nb ventes, nb clients),
   recalculer la valeur depuis CHAQUE mart susceptible de l'exposer,
   puis flagger les écarts > `dq_kpi_tolerance_pct`.

   Grain : 1 ligne par (period_grain, period, kpi_name, source_table).

   Format LONG : ajouter un KPI = 1 CTE de plus + ligne dans `unioned`.
   Pour pivoter par source côté BI :

     select period, kpi_name,
            max(if(source_table='fct_sales',       value, null)) as v_fct_sales,
            max(if(source_table='fct_sales_lines', value, null)) as v_fct_sales_lines
     from {{ ref('dq_kpi_reconciliation') }}
     group by 1, 2;

   Tolérance : 0.5% par défaut (override via `--vars '{dq_kpi_tolerance_pct: 0.01}'`).
   La diff est calculée vs `max(value)` du groupe (= "golden" implicite).
   ------------------------------------------------------------------ #}

{% set tolerance_pct = var('dq_kpi_tolerance_pct', 0.005) %}

with

-- ============================ KPI 1 : CA mensuel ============================
revenue_monthly_fct_sales as (
    select
        'MONTH'                                       as period_grain,
        date_trunc(sale_date, month)                  as period,
        'monthly_revenue_eur'                         as kpi_name,
        'fct_sales'                                   as source_table,
        sum(net_amount_incl_tax_eur)                  as value
    from {{ ref('fct_sales') }}
    where sale_date is not null
    group by 2
),

revenue_monthly_fct_sales_lines as (
    select
        'MONTH'                                       as period_grain,
        date_trunc(sale_date, month)                  as period,
        'monthly_revenue_eur'                         as kpi_name,
        'fct_sales_lines'                             as source_table,
        sum(net_amount_incl_tax_eur)                  as value
    from {{ ref('fct_sales_lines') }}
    where sale_date is not null
    group by 2
),

-- ============================ KPI 2 : Nb ventes mensuel ======================
sales_count_monthly_fct_sales as (
    select
        'MONTH'                                       as period_grain,
        date_trunc(sale_date, month)                  as period,
        'monthly_sales_count'                         as kpi_name,
        'fct_sales'                                   as source_table,
        count(distinct source_ticket_id)              as value
    from {{ ref('fct_sales') }}
    where sale_date is not null
    group by 2
),

sales_count_monthly_fct_sales_lines as (
    select
        'MONTH'                                       as period_grain,
        date_trunc(sale_date, month)                  as period,
        'monthly_sales_count'                         as kpi_name,
        'fct_sales_lines'                             as source_table,
        count(distinct source_ticket_id)              as value
    from {{ ref('fct_sales_lines') }}
    where sale_date is not null
    group by 2
),

-- ============================ KPI 3 : Total clients (all-time) ===============
{# Les filtres diffèrent par mart - on s'attend à des écarts, le DQ les surface.
     fct_customer_metrics : customer_key not null + sale_date not null
     agg_customer_rfm     : + total_orders > 0
     agg_customer_churn   : + total_orders > 0
     fct_customer_cltv    : + total_revenue_eur > 0
#}
customer_count_fct_customer_metrics as (
    select
        'ALL_TIME'                                    as period_grain,
        cast(null as date)                            as period,
        'total_customer_count'                        as kpi_name,
        'fct_customer_metrics'                        as source_table,
        count(distinct customer_key)                  as value
    from {{ ref('fct_customer_metrics') }}
),

customer_count_agg_rfm as (
    select
        'ALL_TIME'                                    as period_grain,
        cast(null as date)                            as period,
        'total_customer_count'                        as kpi_name,
        'agg_customer_rfm'                            as source_table,
        count(distinct customer_key)                  as value
    from {{ ref('agg_customer_rfm') }}
),

customer_count_agg_churn as (
    select
        'ALL_TIME'                                    as period_grain,
        cast(null as date)                            as period,
        'total_customer_count'                        as kpi_name,
        'agg_customer_churn'                          as source_table,
        count(distinct customer_key)                  as value
    from {{ ref('agg_customer_churn') }}
),

customer_count_fct_cltv as (
    select
        'ALL_TIME'                                    as period_grain,
        cast(null as date)                            as period,
        'total_customer_count'                        as kpi_name,
        'fct_customer_cltv'                           as source_table,
        count(distinct customer_key)                  as value
    from {{ ref('fct_customer_cltv') }}
),

-- ============================ UNION ALL ======================================
unioned as (
    select * from revenue_monthly_fct_sales
    union all select * from revenue_monthly_fct_sales_lines
    union all select * from sales_count_monthly_fct_sales
    union all select * from sales_count_monthly_fct_sales_lines
    union all select * from customer_count_fct_customer_metrics
    union all select * from customer_count_agg_rfm
    union all select * from customer_count_agg_churn
    union all select * from customer_count_fct_cltv
),

-- ============================ DIFF vs MAX du groupe ==========================
diffs as (
    select
        period_grain,
        period,
        kpi_name,
        source_table,
        value,
        max(value) over (partition by period_grain, period, kpi_name)
            as baseline_value,
        safe_divide(
            abs(value - max(value) over (partition by period_grain, period, kpi_name)),
            nullif(max(value) over (partition by period_grain, period, kpi_name), 0)
        ) as diff_pct
    from unioned
)

select
    period_grain,
    period,
    kpi_name,
    source_table,
    value,
    baseline_value,
    value - baseline_value                            as diff_abs,
    diff_pct,
    coalesce(diff_pct, 0) <= {{ tolerance_pct }}      as is_consistent,
    {{ tolerance_pct }}                               as tolerance_pct,
    current_timestamp()                               as dq_built_at
from diffs
order by period_grain, period desc, kpi_name, source_table
