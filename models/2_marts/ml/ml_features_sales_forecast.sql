{{ config(
    materialized = 'table',
    cluster_by = ['series_id'],
    tags = ['gold', 'mart', 'domain:ml', 'ml:features', 'ml:sales_forecast']
) }}

{# ------------------------------------------------------------------
   ML FEATURES - série temporelle pour BQML ARIMA_PLUS sales forecast.

   Grain : 1 ligne par (`series_id`, `ds`).
   - series_id : identifiant de série (par défaut, par store_key x banner ;
     on peut décliner par (store_key, brand) ou (store_key, family) pour
     des séries plus fines en bumpant la granularité ici).
   - ds        : date journalière (TIMESTAMP attendu par ARIMA_PLUS).
   - y         : revenue_incl_tax_eur du jour pour cette série.

   Pré-requis pour ARIMA_PLUS :
     - >=20 points historiques par série
     - pas de gros trous (les zéros sont OK, ARIMA gère les NULLs)

   On commence simple : 1 série par magasin. Pour passer en
   (store, family) ou (store, product), changer `series_id` ici et
   re-train le modèle BQML aval.
   ------------------------------------------------------------------ #}

with sales as (
    select
        store_key,
        sale_date,
        net_amount_incl_tax_eur
    from {{ ref('fct_sales') }}
    where store_key is not null
      and sale_date is not null
      and sale_date >= date('{{ var("analysis_start_date") }}')
),

stores as (
    select store_key, banner, country
    from {{ ref('dim_stores') }}
),

aggregated as (
    select
        s.store_key as series_id,
        timestamp(s.sale_date) as ds,
        sum(s.net_amount_incl_tax_eur) as y
    from sales s
    group by s.store_key, s.sale_date
),

-- Densifier les séries (combler les jours sans vente avec 0)
date_spine as (
    select dt
    from unnest(generate_date_array(
        date('{{ var("analysis_start_date") }}'),
        current_date(),
        interval 1 day
    )) as dt
),

series_dates as (
    select
        a.series_id,
        timestamp(d.dt) as ds
    from (select distinct series_id from aggregated) a
    cross join date_spine d
),

dense as (
    select
        sd.series_id,
        sd.ds,
        coalesce(a.y, 0) as y
    from series_dates sd
    left join aggregated a
        on a.series_id = sd.series_id
       and a.ds = sd.ds
)

select
    d.series_id,
    d.ds,
    d.y,
    s.banner as series_banner,
    s.country as series_country
from dense d
left join stores s on s.store_key = d.series_id
