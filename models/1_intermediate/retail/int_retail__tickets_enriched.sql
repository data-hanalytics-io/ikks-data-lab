{{ config(
    materialized = 'ephemeral',
    tags = ['silver', 'intermediate', 'domain:retail']
) }}

{# COUCHE SILVER / intermediate
   Enrichit les tickets Dotsoft avec :
     - les agrégats au niveau ligne (réconciliation entête vs lignes)
     - les FKs aval pour les dimensions conformes
   Sortie utilisée par fct_sales (gold). #}

with tickets as (
    select * from {{ ref('stg_dotsoft__tickets') }}
),

lines as (
    select * from {{ ref('stg_dotsoft__lignes_ticket') }}
),

lines_agg as (
    select
        id_ticket,
        count(*)                              as line_count,
        sum(quantite_nette)                   as agg_quantite_nette,
        sum(quantite_vendue)                  as agg_quantite_vendue,
        sum(quantite_retournee)               as agg_quantite_retournee,
        sum(montant_net_ttc_euro)             as agg_montant_net_ttc_euro,
        sum(montant_net_ht_euro)              as agg_montant_net_ht_euro,
        sum(montant_remise_ttc_euro)          as agg_montant_remise_ttc_euro,
        sum(marge_client)                     as agg_marge_client
    from lines
    group by id_ticket
)

select
    t.id_ticket,
    t.code_consommateur,
    t.code_compte_fidelite,
    t.code_magasin,
    t.code_campagne_commerciale_1,
    t.code_campagne_commerciale_2,
    t.date_ticket,
    t.heure_ticket,
    t.date_commande_reelle_eshop,
    t.devise                                 as currency_code,

    t.quantite_nette_ticket,
    t.quantite_vendue_ticket,
    t.quantite_retour_ticket,

    t.montant_net_ttc_euro,
    t.montant_net_ttc_devise,
    t.montant_net_ht_euro,
    t.montant_net_ht_devise,
    t.montant_remise_ttc_euro,
    t.montant_remise_ttc_devise,
    t.montant_remise_ht_euro,
    t.montant_remise_ht_devise,

    t.montant_bon_achat_emis_euro,
    t.montant_bon_achat_util_euro,
    t.nombre_de_points_utilises,
    t.nombre_de_points_acquis,

    t.soldes                                 as is_sale_period,
    t.promotion_hors_solde                   as is_offsale_promo,
    t.id_caisse,
    t.nom_employe,
    t.code_barre_ticket,

    coalesce(la.line_count, 0)               as line_count,
    coalesce(la.agg_quantite_nette, 0)       as agg_quantite_nette,
    coalesce(la.agg_quantite_vendue, 0)      as agg_quantite_vendue,
    coalesce(la.agg_quantite_retournee, 0)   as agg_quantite_retournee,
    coalesce(la.agg_montant_net_ttc_euro, 0) as agg_montant_net_ttc_euro,
    coalesce(la.agg_montant_net_ht_euro, 0)  as agg_montant_net_ht_euro,
    coalesce(la.agg_montant_remise_ttc_euro, 0) as agg_montant_remise_ttc_euro,
    coalesce(la.agg_marge_client, 0)         as agg_marge_client,

    t._ingested_at,
    t._dbt_invocation_id
from tickets t
left join lines_agg la on la.id_ticket = t.id_ticket
