{{ config(
    materialized = 'table',
    cluster_by = ['customer_key'],
    tags = ['gold', 'mart', 'domain:ml', 'ml:features', 'ml:next_purchase']
) }}

{# ------------------------------------------------------------------
   ML FEATURES - prédiction de la date du prochain achat (régression).

   Grain : 1 ligne par achat historique (`customer_key`, `purchase_seq`).
   Pour chaque achat à la position N, on calcule :
     - features observées au moment de cet achat
     - LABEL = nombre de jours jusqu'à l'achat N+1
       (NULL si pas de N+1 -> ligne exclue du training)

   Cible idéale : modèle de régression BQML BOOSTED_TREE_REGRESSOR
   qui prédit days_until_next_purchase à partir du dernier comportement.

   Le set "predict" expose 1 ligne par customer avec la position de
   leur dernier achat connu et toutes les features pré-calculées.
   ------------------------------------------------------------------ #}

with sales as (
    select
        customer_key,
        source_ticket_id,
        sale_date,
        net_amount_incl_tax_eur,
        store_key
    from {{ ref('fct_sales') }}
    where customer_key is not null and sale_date is not null
),

sequenced as (
    select
        s.*,
        row_number() over (partition by customer_key order by sale_date, source_ticket_id) as purchase_seq,
        count(*) over (partition by customer_key) as total_purchases
    from sales s
),

with_lead as (
    select
        s.customer_key,
        s.source_ticket_id,
        s.sale_date,
        s.net_amount_incl_tax_eur,
        s.store_key,
        s.purchase_seq,
        s.total_purchases,
        lead(s.sale_date) over (partition by s.customer_key order by s.sale_date, s.source_ticket_id) as next_sale_date,

        -- Récence au moment de l'achat = délai depuis l'achat précédent
        date_diff(s.sale_date,
                  lag(s.sale_date) over (partition by s.customer_key order by s.sale_date, s.source_ticket_id),
                  day) as days_since_prev_purchase,

        -- Cumul historique au moment de l'achat (avant lui inclus)
        sum(s.net_amount_incl_tax_eur) over (
            partition by s.customer_key
            order by s.sale_date, s.source_ticket_id
            rows between unbounded preceding and current row
        ) as cumulative_revenue_at_obs

    from sequenced s
),

training as (
    select
        wl.*,
        date_diff(wl.next_sale_date, wl.sale_date, day) as label_days_until_next_purchase,
        'train' as split
    from with_lead wl
    where wl.next_sale_date is not null  -- on a un N+1 observé
),

prediction as (
    -- 1 ligne par client : leur dernier achat connu, pour prédire le prochain
    select
        wl.*,
        cast(null as int64) as label_days_until_next_purchase,
        'predict' as split
    from with_lead wl
    where wl.purchase_seq = wl.total_purchases
),

unioned as (
    select * from training
    union all
    select * from prediction
)

select
    u.customer_key,
    u.source_ticket_id,
    u.sale_date as observation_date,
    u.split,
    u.purchase_seq,
    u.total_purchases,
    u.days_since_prev_purchase,
    u.cumulative_revenue_at_obs,
    u.net_amount_incl_tax_eur as last_basket_value,

    -- Features dim_customers
    c.country,
    c.marketing_optin_status,
    c.age_years,
    c.civilite_court,
    c.has_children_flag,

    -- Features dim_stores (du store de l'achat)
    s.banner as store_banner,
    s.sales_channel as store_channel,
    s.region as store_region,

    -- Saisonnalité
    extract(month from u.sale_date) as obs_month,
    extract(dayofweek from u.sale_date) as obs_dow,

    u.label_days_until_next_purchase,

    current_timestamp() as features_built_at
from unioned u
left join {{ ref('dim_customers') }} c using (customer_key)
left join {{ ref('dim_stores') }} s using (store_key)
