---
name: ikks-analyse-bigquery
description: >-
  Démarche d'analyse sur le data lab IKKS (BigQuery). À utiliser dès qu'une
  question porte sur les ventes, les clients, les produits, les magasins ou les
  campagnes IKKS, ou qu'il faut écrire du SQL sur le projet `ikks-data-lab` :
  choix de la bonne table, maîtrise des coûts, restitution honnête des chiffres.
---

# Analyser le data lab IKKS

Le serveur MCP `ikks-bigquery` donne accès à l'entrepôt BigQuery d'IKKS avec les
droits Google de l'utilisateur. Cette skill décrit la démarche ; les tools
fournissent les données et les définitions.

## Toujours commencer par le contexte

Appeler `context_overview` avant la première requête d'une conversation. Cela
donne les modèles disponibles, leur couche, et les paramètres métier du projet
(fenêtre de churn, seuils VIP, date de début des analyses). Ne jamais deviner un
nom de table : la chercher avec `dbt_search_models`.

Si la question porte sur un indicateur nommé (CA, panier moyen, churn, marge,
rétention), consulter `kpi_list` puis `kpi_get` **avant** d'écrire du SQL. Une
définition existe déjà et fait autorité ; la réinventer produit un chiffre qui ne
correspondra pas à la BI.

## Choisir la bonne table

L'entrepôt suit une architecture médaillon. Le réflexe est d'aller au plus haut
niveau qui répond à la question :

| Besoin | Table à viser |
|---|---|
| Un KPI déjà agrégé par client | `agg_customer_*`, `fct_customer_metrics` |
| Un KPI déjà agrégé par produit | `agg_product_abc`, `fct_product_performance` |
| Ventes magasin par jour, magasin, canal | `fct_sales` (grain ticket) |
| Analyse par article, taille, coloris, marge | `fct_sales_lines` (grain ligne) |
| Attributs client, produit, magasin, campagne | `dim_*` |
| Ventes eshop | `agg_sfcc_sales_daily`, `fct_sfcc_orders` |
| Trafic, tunnel et conversion web | `fct_ga4_eshop_funnel`, `agg_ga4_eshop_kpis` |
| Dépense media, ROAS, acquisition | `agg_marketing_channel_daily`, `agg_marketing_channel_customers_daily` |
| Stock, écoulement, rupture | `agg_stock_position`, `agg_store_sell_through`, `fct_inetum__inventory_position` |
| Logistique et expédition depuis magasin | `fct_proximis__ship_from_store_orders` |
| Engagement email et SMS | `fct_marketing_engagement` |

Les modèles `stg_*` sont de la donnée intermédiaire : ils ne servent qu'à
investiguer une anomalie, jamais à produire un chiffre communiqué. Les modèles
`int_*` sont `ephemeral` et n'existent pas comme tables.

Le grain est le piège principal : `fct_sales` est au ticket, `fct_sales_lines` à
la ligne article. Joindre les deux sans agréger double le chiffre d'affaires.

Le catalogue est une photographie prise à la génération du serveur. Si une table
annoncée n'existe pas, utiliser `bq_find_table` pour trouver sa localisation
réelle, et `context_validate` pour mesurer l'écart global. L'entrepôt tranche
toujours, pas le catalogue. Une table peut aussi exister et être **vide** : la
fiche `dbt_get_model` l'indique, et un total à zéro dans ce cas n'est pas un
résultat métier mais une panne de pipeline.

## Ne pas mélanger les périmètres de vente

Trois périmètres coexistent et répondent à des questions différentes :

- **Magasin** (`fct_sales`) : encaissements des caisses, marketplace incluse.
- **Eshop** (`agg_sfcc_sales_daily`) : commandes du site, frais de port inclus
  dans `revenue_incl_tax`, données ventilées par devise.
- **Web** (marts GA4) : mesure d'audience et CA attribué en last click sur le
  trafic consenti — un proxy, jamais le CA de référence.

Nommer le périmètre dans la réponse. Ne pas additionner les trois, et ne pas
présenter un écart entre GA4 et SFCC comme une anomalie : ils ne mesurent pas la
même chose.

## Maîtriser le coût

BigQuery facture le volume scanné, et une table de ventes non filtrée coûte cher
pour rien.

- Les faits volumineux sont partitionnés par date : `sale_date` pour les ventes
  magasin, `order_date` pour l'eshop et l'OMS, `session_date` pour GA4,
  `activity_date` pour le media, `snap_date` pour le stock. **Toujours filtrer
  dessus** ; `dbt_get_model` donne la colonne de partition de chaque table.
- Les marts GA4 sont les plus gros de l'entrepôt (plusieurs centaines de millions
  de lignes) : y filtrer la date n'est pas une optimisation, c'est une nécessité.
- Sélectionner les colonnes utiles plutôt que `select *` : BigQuery facture au
  nombre de colonnes lues.
- En cas de doute sur le volume, passer par `bq_dry_run` : c'est gratuit et cela
  donne le coût estimé avant exécution.
- Une requête refusée pour dépassement de plafond n'est pas un blocage à
  contourner, c'est le signal qu'il faut resserrer le périmètre ou viser une table
  agrégée.

## Restituer honnêtement

Un chiffre sans périmètre n'est pas un résultat. Préciser systématiquement :

- la période exacte, et si elle est complète ou en cours ;
- TTC ou HT, et la devise (les colonnes `*_local` ne sont pas en euros) ;
- si le périmètre est « clients identifiés » (marts CRM) ou « toutes ventes »
  (`fct_sales`, qui inclut l'anonyme) — l'écart entre les deux est normal et doit
  être expliqué, jamais corrigé en silence ;
- si les montants sont nets des retours, ce qui est le cas de toutes les mesures
  `net_*`.

Avant de communiquer un chiffre de CA, vérifier `data_freshness` sur la couche
gold et exécuter le KPI `coherence_kpi` : si la réconciliation est en échec sur la
période, le dire plutôt que de présenter le chiffre comme fiable.

Quand un résultat surprend, chercher l'explication dans les données avant de
conclure : un taux de retour qui explose en fin de saison, une vélocité produit
diluée par un lancement récent, un mois en cours incomplet. Signaler l'hypothèse
plutôt que de livrer une conclusion fausse.

## Ce que le serveur ne permet pas

Lecture seule, exclusivement. Aucun `CREATE`, `INSERT`, `UPDATE`, `DELETE`, ni SQL
procédural. Pour matérialiser un calcul, la voie est un modèle dbt et une pull
request sur le dépôt `ikks-data-lab`, pas une table temporaire.

Les données personnelles sont hachées à la source (`email_hash`, `nom_hash`,
`tel_mobile_hash`) : il n'est pas possible d'identifier nominativement un client,
et il ne faut pas chercher à le faire.
