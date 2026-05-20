{{ config(
    materialized = 'table',
    cluster_by = ['cohort_month'],
    tags = ['gold', 'mart', 'domain:crm', 'aggregation', 'customer_analytics']
) }}

{# ------------------------------------------------------------------
   COUCHE GOLD / domaine crm - cohortes de rétention mensuelles.

   Grain : 1 ligne par (`cohort_month`, `months_since_signup`).

   Pour chaque cohorte mensuelle (= mois du 1er achat client) :
     - cohort_size              = nombre de clients dans la cohorte
     - active_customers         = clients de la cohorte ayant racheté au mois M
     - retention_rate           = active_customers / cohort_size
     - cumulative_retention     = clients ayant fait au moins 1 rachat depuis

   Sortie classique en triangle (cohort_month x months_since_signup).

   Filtre : cohortes >= var('analysis_start_date') pour limiter la
   profondeur historique (2025+).
   ------------------------------------------------------------------ #}

with sales as (
    select
        customer_key,
        sale_date
    from {{ ref('fct_sales') }}
    where customer_key is not null
      and sale_date is not null
),

first_purchase as (
    select
        customer_key,
        date_trunc(min(sale_date), month) as cohort_month
    from sales
    group by customer_key
),

cohort_size as (
    select
        cohort_month,
        count(distinct customer_key) as cohort_size
    from first_purchase
    where cohort_month >= date('{{ var("analysis_start_date") }}')
    group by cohort_month
),

customer_months as (
    select
        s.customer_key,
        fp.cohort_month,
        date_trunc(s.sale_date, month) as activity_month
    from sales s
    join first_purchase fp using (customer_key)
    where fp.cohort_month >= date('{{ var("analysis_start_date") }}')
),

retention as (
    select
        cohort_month,
        date_diff(activity_month, cohort_month, month) as months_since_signup,
        count(distinct customer_key) as active_customers
    from customer_months
    group by cohort_month, months_since_signup
),

joined as (
    select
        r.cohort_month,
        cs.cohort_size,
        r.months_since_signup,
        r.active_customers,
        safe_divide(r.active_customers, cs.cohort_size) as retention_rate
    from retention r
    join cohort_size cs using (cohort_month)
)

select
    *,
    -- Mois calendaire correspondant
    date_add(cohort_month, interval months_since_signup month) as activity_month,
    current_timestamp() as agg_built_at
from joined
-- pas d'ORDER BY ici : incompatible avec cluster_by côté BigQuery
