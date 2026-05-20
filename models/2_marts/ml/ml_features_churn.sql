{{ config(
    materialized = 'table',
    cluster_by = ['customer_key'],
    tags = ['gold', 'mart', 'domain:ml', 'ml:features', 'ml:churn']
) }}

{# ------------------------------------------------------------------
   ML FEATURES - prédiction du churn client (classification binaire).

   Grain : 1 ligne par `customer_key`.

   Label : `is_churned_in_window` = 1 si le client n'a pas racheté
   dans les `var('churn_window_days')` jours qui ont suivi la
   date d'observation (T - 2*window).

   Approche train/test temporel :
     - observation_date = T - 2*window
     - features        = comportement jusqu'à observation_date
     - label           = inactivité observée entre obs+0 et obs+window

   Set "predict" : observation_date = T, label inconnu (à scorer
   par le modèle BQML aval).
   ------------------------------------------------------------------ #}

{% set window = var('churn_window_days') %}

with sales as (
    select customer_key, source_ticket_id, sale_date, net_amount_incl_tax_eur
    from {{ ref('fct_sales') }}
    where customer_key is not null and sale_date is not null
),

-- Set entraînement : observation à T - 2*window
training as (
    select
        customer_key,
        'train' as split,
        date_sub(current_date(), interval {{ 2 * window }} day) as observation_date,

        -- Features avant observation
        count(distinct case when sale_date < date_sub(current_date(), interval {{ 2 * window }} day)
                            then source_ticket_id end) as historical_orders,
        sum(case when sale_date < date_sub(current_date(), interval {{ 2 * window }} day)
                 then net_amount_incl_tax_eur else 0 end) as historical_revenue_eur,
        date_diff(date_sub(current_date(), interval {{ 2 * window }} day),
                  max(case when sale_date < date_sub(current_date(), interval {{ 2 * window }} day)
                           then sale_date end), day) as days_since_last_order_at_obs,
        date_diff(date_sub(current_date(), interval {{ 2 * window }} day),
                  min(case when sale_date < date_sub(current_date(), interval {{ 2 * window }} day)
                           then sale_date end), day) as customer_age_at_obs,

        -- LABEL : 1 si pas d'achat entre obs et obs + window
        (count(distinct case when sale_date >= date_sub(current_date(), interval {{ 2 * window }} day)
                              and sale_date < date_sub(current_date(), interval {{ window }} day)
                             then source_ticket_id end) = 0) as is_churned_in_window

    from sales
    group by customer_key
    -- On exige au moins 1 achat avant la date d'observation
    having historical_orders > 0
),

-- Set de prédiction : observation = today
prediction as (
    select
        customer_key,
        'predict' as split,
        current_date() as observation_date,
        count(distinct source_ticket_id) as historical_orders,
        sum(net_amount_incl_tax_eur) as historical_revenue_eur,
        date_diff(current_date(), max(sale_date), day) as days_since_last_order_at_obs,
        date_diff(current_date(), min(sale_date), day) as customer_age_at_obs,
        cast(null as boolean) as is_churned_in_window
    from sales
    group by customer_key
    having historical_orders > 0
),

unioned as (
    select * from training
    union all
    select * from prediction
)

select
    u.customer_key,
    u.split,
    u.observation_date,
    u.historical_orders,
    u.historical_revenue_eur,
    u.days_since_last_order_at_obs,
    u.customer_age_at_obs,

    -- Features dérivées
    safe_divide(u.historical_revenue_eur, nullif(u.historical_orders, 0)) as avg_basket_value_at_obs,
    safe_divide(u.historical_orders * 365.0, nullif(u.customer_age_at_obs, 0)) as order_frequency_per_year_at_obs,

    -- Features dim_customers (statiques)
    c.country,
    c.marketing_optin_status,
    c.civilite_court,
    c.age_years,
    c.has_children_flag,
    c.language_code,

    u.is_churned_in_window,

    current_timestamp() as features_built_at
from unioned u
left join {{ ref('dim_customers') }} c using (customer_key)
