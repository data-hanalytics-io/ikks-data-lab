{{ config(
    materialized = 'table',
    cluster_by = ['product_key'],
    tags = ['gold', 'mart', 'domain:ml', 'ml:features', 'ml:stock_turnover']
) }}

{# ------------------------------------------------------------------
   ML FEATURES - prédiction d'écoulement de stock par produit.

   Grain : 1 ligne par `product_key`.

   Cible (label) :
     units_sold_next_30d : nombre d'unités vendues dans les 30 jours
                           SUIVANT la date d'observation
                           (= current_date - 30 jours).

   Features : historiques de vélocité, attributs produit, saisonnalité.

   Train/test split temporel : on calcule deux versions ici via
   observation_date :
     - observation_date = current_date - 60j : features T-60 -> T-30, label T-30 -> T-0
     - observation_date = current_date - 30j : features T-30 -> T-0, label inconnu (= pred set)

   Note : on suppose qu'il n'y a pas de table de stock dédiée
   (à brancher avec dotsoft_articles si dispo). À défaut, on prédit
   ici le **rythme de vente** futur, proxy de la rotation stock.
   ------------------------------------------------------------------ #}

with sales as (
    select product_key, sale_date, sold_quantity, net_amount_incl_tax_eur, returned_quantity
    from {{ ref('fct_sales_lines') }}
    where product_key is not null and sale_date is not null
),

-- Set d'entraînement : observation à T-60j, label à T-30j -> T-0j
training as (
    select
        product_key,
        'train' as split,
        date_sub(current_date(), interval 60 day) as observation_date,

        -- Features : 30j -> 60j avant observation, 90j -> 60j, 180j -> 60j
        sum(case when sale_date between date_sub(current_date(), interval 90 day)
                                    and date_sub(current_date(), interval 60 day)
                 then sold_quantity else 0 end) as units_sold_30d_before_obs,
        sum(case when sale_date between date_sub(current_date(), interval 120 day)
                                    and date_sub(current_date(), interval 60 day)
                 then sold_quantity else 0 end) as units_sold_60d_before_obs,
        sum(case when sale_date between date_sub(current_date(), interval 240 day)
                                    and date_sub(current_date(), interval 60 day)
                 then sold_quantity else 0 end) as units_sold_180d_before_obs,
        sum(case when sale_date between date_sub(current_date(), interval 90 day)
                                    and date_sub(current_date(), interval 60 day)
                 then returned_quantity else 0 end) as units_returned_30d_before_obs,

        -- LABEL : ventes des 30 jours suivants l'observation = T-60 à T-30
        sum(case when sale_date between date_sub(current_date(), interval 60 day)
                                    and date_sub(current_date(), interval 30 day)
                 then sold_quantity else 0 end) as label_units_sold_next_30d

    from sales
    group by product_key
),

-- Set de prédiction : observation = current_date - 30j, label = inconnu
prediction as (
    select
        product_key,
        'predict' as split,
        date_sub(current_date(), interval 30 day) as observation_date,

        sum(case when sale_date between date_sub(current_date(), interval 60 day)
                                    and date_sub(current_date(), interval 30 day)
                 then sold_quantity else 0 end) as units_sold_30d_before_obs,
        sum(case when sale_date between date_sub(current_date(), interval 90 day)
                                    and date_sub(current_date(), interval 30 day)
                 then sold_quantity else 0 end) as units_sold_60d_before_obs,
        sum(case when sale_date between date_sub(current_date(), interval 210 day)
                                    and date_sub(current_date(), interval 30 day)
                 then sold_quantity else 0 end) as units_sold_180d_before_obs,
        sum(case when sale_date between date_sub(current_date(), interval 60 day)
                                    and date_sub(current_date(), interval 30 day)
                 then returned_quantity else 0 end) as units_returned_30d_before_obs,

        cast(null as int64) as label_units_sold_next_30d

    from sales
    group by product_key
),

unioned as (
    select * from training
    union all
    select * from prediction
)

select
    u.product_key,
    u.split,
    u.observation_date,
    u.units_sold_30d_before_obs,
    u.units_sold_60d_before_obs,
    u.units_sold_180d_before_obs,
    u.units_returned_30d_before_obs,

    -- Features dérivées
    safe_divide(u.units_returned_30d_before_obs, nullif(u.units_sold_30d_before_obs, 0)) as return_rate_30d,
    safe_divide(u.units_sold_60d_before_obs - u.units_sold_30d_before_obs, nullif(u.units_sold_60d_before_obs, 0)) as velocity_trend_60v30,

    -- Attributs produit (features catégorielles)
    p.brand,
    p.family,
    p.gender_target,
    p.season,
    p.activity,

    -- Saisonnalité
    extract(month from u.observation_date) as obs_month,
    extract(quarter from u.observation_date) as obs_quarter,

    u.label_units_sold_next_30d,

    current_timestamp() as features_built_at
from unioned u
left join {{ ref('dim_products') }} p using (product_key)
