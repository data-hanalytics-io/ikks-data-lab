{{ config(
    materialized = 'incremental',
    incremental_strategy = 'merge',
    unique_key = 'sales_line_key',
    partition_by = {
        "field": "sale_date",
        "data_type": "date",
        "granularity": "day"
    },
    cluster_by = ['store_key', 'product_key'],
    tags = ['gold', 'mart', 'domain:retail', 'tier-1']
) }}

{# COUCHE GOLD - fait ventes ligne (Kimball).
   Grain : 1 ligne par `id_ligne` (= une ligne article d'un ticket). #}

with lines_raw as (
    select * from {{ ref('stg_dotsoft__lignes_ticket') }}
),

-- Dedupe : `id_ligne` n'est pas unique côté source (~446k doublons).
-- On garde la dernière version ingérée.
lines as (
    select * except(_rn)
    from (
        select
            *,
            row_number() over (
                partition by id_ligne
                order by _ingested_at desc nulls last
            ) as _rn
        from lines_raw
        where id_ligne is not null
    )
    where _rn = 1
),

-- Dedup tickets par id_ticket (~194k doublons côté source).
tickets as (
    select id_ticket, date_ticket, code_magasin, code_consommateur, devise
    from (
        select
            id_ticket, date_ticket, code_magasin, code_consommateur, devise, _ingested_at,
            row_number() over (
                partition by id_ticket
                order by _ingested_at desc nulls last
            ) as _rn
        from {{ ref('stg_dotsoft__tickets') }}
        where id_ticket is not null
    )
    where _rn = 1
),

joined as (
    select
        l.id_ligne,
        l.id_ticket,
        t.date_ticket                            as sale_date,
        l.code_rct,
        t.code_magasin,
        t.code_consommateur,
        t.devise                                 as currency_code,

        l.quantite_nette,
        l.quantite_vendue,
        l.quantite_retournee,
        l.montant_net_ttc_euro,
        l.montant_net_ttc_devise,
        l.montant_net_ht_euro,
        l.montant_net_ht_devise,
        l.montant_remise_ttc_euro,
        l.montant_remise_ttc_devise,
        l.montant_remise_ht_euro,
        l.montant_remise_ht_devise,
        l.libelle_remise,
        l.taux_tva,
        l.code_promotion_manuelle,
        l.code_campgane_principal                as code_campagne_principale,
        l.code_campgane_secondaire               as code_campagne_secondaire,
        l.marge_client,
        l._ingested_at,
        l._dbt_invocation_id
    from lines l
    left join tickets t on t.id_ticket = l.id_ticket

    {% if is_incremental() %}
        where t.date_ticket > (
            select coalesce(max(sale_date), date('1900-01-01'))
                 - interval {{ var('incremental_lookback_days') }} day
            from {{ this }}
        )
    {% endif %}
),

products as (
    {# Attributs produit dénormalisés dans la fact pour éviter une jointure
       systématique sur dim_products côté BI (slicing fréquent par
       marque/famille/catégorie). Type-1 : un rename produit se propage à
       tout l'historique au prochain rebuild. #}
    select
        product_key,
        code_rct,
        code_article,
        code_taille,
        code_coloris,
        libelle_coloris_commercial,
        product_name,
        article_name,
        product_type,
        brand,
        sector,
        activity,
        family,
        gender_target,
        shape,
        sub_shape,
        creation_theme,
        originality,
        age_range,
        season
    from {{ ref('dim_products') }}
),

stores as (
    {# Attributs magasin dénormalisés (mêmes raisons que pour products). #}
    select
        store_key,
        code_magasin,
        store_name,
        store_status,
        store_group,
        distribution_entity,
        banner,
        country,
        region,
        macro_region,
        city,
        postal_code,
        sales_channel,
        language_code,
        lifecycle_status
    from {{ ref('dim_stores') }}
),

customers as (select customer_key, dotsoft_customer_id from {{ ref('dim_customers') }})

select
    {{ surrogate_key(["j.id_ligne"]) }}                 as sales_line_key,
    j.id_ligne                                          as source_line_id,
    j.id_ticket                                         as source_ticket_id,

    p.product_key,
    s.store_key,
    c.customer_key,

    -- Attributs produit dénormalisés (cf. CTE `products`)
    p.code_article,
    p.code_taille,
    p.code_coloris,
    p.libelle_coloris_commercial                        as color_name,
    p.product_name,
    p.article_name,
    p.product_type,
    p.brand,
    p.sector,
    p.activity,
    p.family,
    p.gender_target,
    p.shape,
    p.sub_shape,
    p.creation_theme,
    p.originality,
    p.age_range,
    p.season,

    -- Attributs magasin dénormalisés (cf. CTE `stores`)
    s.store_name,
    s.store_status,
    s.store_group,
    s.distribution_entity,
    s.banner,
    s.country                                           as store_country,
    s.region                                            as store_region,
    s.macro_region                                      as store_macro_region,
    s.city                                              as store_city,
    s.postal_code                                       as store_postal_code,
    s.sales_channel,
    s.language_code                                     as store_language_code,
    s.lifecycle_status                                  as store_lifecycle_status,

    j.sale_date,
    j.currency_code,

    j.quantite_nette                                    as net_quantity,
    j.quantite_vendue                                   as sold_quantity,
    j.quantite_retournee                                as returned_quantity,

    j.montant_net_ttc_euro                              as net_amount_incl_tax_eur,
    j.montant_net_ht_euro                               as net_amount_excl_tax_eur,
    j.montant_remise_ttc_euro                           as discount_incl_tax_eur,
    j.montant_remise_ht_euro                            as discount_excl_tax_eur,
    j.montant_net_ttc_devise                            as net_amount_incl_tax_local,
    j.montant_net_ht_devise                             as net_amount_excl_tax_local,

    j.libelle_remise                                    as discount_label,
    j.taux_tva                                          as vat_rate,
    j.code_promotion_manuelle                           as manual_promo_code,
    j.code_campagne_principale,
    j.code_campagne_secondaire,
    j.marge_client                                      as customer_margin,

    j._ingested_at,
    j._dbt_invocation_id,
    current_timestamp()                                 as fct_built_at
from joined j
left join products  p on p.code_rct          = j.code_rct
left join stores    s on s.code_magasin      = j.code_magasin
left join customers c on c.dotsoft_customer_id = safe_cast(j.code_consommateur as int64)
