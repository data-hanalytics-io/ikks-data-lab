{{ config(
    materialized = 'incremental',
    incremental_strategy = 'merge',
    unique_key = 'sales_key',
    on_schema_change = 'append_new_columns',
    partition_by = {
        "field": "sale_date",
        "data_type": "date",
        "granularity": "day"
    },
    cluster_by = ['store_key', 'customer_key'],
    tags = ['gold', 'mart', 'domain:retail', 'tier-1']
) }}

{# COUCHE GOLD - fait ventes (Kimball).
   Grain : 1 ligne par `id_ticket` Dotsoft.
   FKs résolues via les surrogate keys des dimensions conformes. #}

with tickets_raw as (
    select * from {{ ref('int_retail__tickets_enriched') }}
    {% if is_incremental() %}
        where date_ticket > (
            select coalesce(max(sale_date), date('1900-01-01'))
                 - interval {{ var('incremental_lookback_days') }} day
            from {{ this }}
        )
    {% endif %}
),

-- Dotsoft a des `id_ticket` dupliqués côté source (~194k doublons en dev).
-- On garde la version la plus récente par `_ingested_at`. Filtre aussi
-- les tickets sans `date_ticket` parseable (~1.3M lignes invalides).
tickets as (
    select * except(_rn)
    from (
        select
            *,
            row_number() over (
                partition by id_ticket
                order by _ingested_at desc nulls last
            ) as _rn
        from tickets_raw
        where id_ticket is not null
          and date_ticket is not null
    )
    where _rn = 1
),

customers as (
    select customer_key, dotsoft_customer_id from {{ ref('dim_customers') }}
),

stores as (
    {# Attributs magasin dénormalisés dans la fact pour éviter une jointure
       systématique sur dim_stores côté BI (slicing fréquent par
       enseigne/groupe/région). Ces colonnes sont type-1 : un rename de
       magasin se propage à tout l'historique au prochain rebuild. Passer
       dim_stores en SCD2 si on a besoin de figer le nom au moment de la
       vente. #}
    select
        store_key,
        code_magasin,
        store_name,
        store_group,
        banner,
        region,
        city
    from {{ ref('dim_stores') }}
),

campaigns as (
    select campaign_key, campaign_business_id, source_system from {{ ref('dim_campaigns') }}
    where source_system = 'dotsoft'
)

select
    {{ surrogate_key(["t.id_ticket"]) }}                  as sales_key,
    t.id_ticket                                           as source_ticket_id,

    cu.customer_key,
    st.store_key,
    cp.campaign_key,

    -- Attributs magasin dénormalisés (cf. CTE `stores`)
    st.store_name,
    st.store_group,
    st.banner,
    st.region                                             as store_region,
    st.city                                               as store_city,

    t.date_ticket                                         as sale_date,
    t.heure_ticket                                        as sale_time,
    t.currency_code,

    t.is_sale_period,
    t.is_offsale_promo,
    t.id_caisse                                           as register_id,
    t.nom_employe                                         as cashier_name,
    t.code_barre_ticket                                   as ticket_barcode,

    t.quantite_nette_ticket                               as net_quantity,
    t.quantite_vendue_ticket                              as sold_quantity,
    t.quantite_retour_ticket                              as returned_quantity,

    t.montant_net_ttc_euro                                as net_amount_incl_tax_eur,
    t.montant_net_ht_euro                                 as net_amount_excl_tax_eur,
    t.montant_remise_ttc_euro                             as discount_incl_tax_eur,
    t.montant_remise_ht_euro                              as discount_excl_tax_eur,
    t.montant_net_ttc_devise                              as net_amount_incl_tax_local,
    t.montant_net_ht_devise                               as net_amount_excl_tax_local,

    t.montant_bon_achat_emis_euro                         as voucher_emitted_eur,
    t.montant_bon_achat_util_euro                         as voucher_used_eur,
    t.nombre_de_points_acquis                             as loyalty_points_earned,
    t.nombre_de_points_utilises                           as loyalty_points_burned,

    t.line_count,
    t.agg_quantite_vendue                                 as line_total_sold_quantity,
    t.agg_quantite_retournee                              as line_total_returned_quantity,
    t.agg_montant_net_ttc_euro                            as line_total_net_incl_tax_eur,
    t.agg_montant_net_ht_euro                             as line_total_net_excl_tax_eur,
    t.agg_marge_client                                    as line_total_margin,

    case
        when t.quantite_nette_ticket = 0 then null
        else safe_divide(t.montant_net_ttc_euro, t.quantite_nette_ticket)
    end                                                   as average_item_price_eur,

    t._ingested_at,
    t._dbt_invocation_id,
    current_timestamp()                                   as fct_built_at
from tickets t
left join customers cu on cu.dotsoft_customer_id = safe_cast(t.code_consommateur as int64)
left join stores st    on st.code_magasin       = t.code_magasin
left join campaigns cp on cp.campaign_business_id = t.code_campagne_commerciale_1
