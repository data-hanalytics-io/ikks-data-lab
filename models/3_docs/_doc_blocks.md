{% docs medallion_overview %}
**Architecture médaillon**

| Couche | Rôle | Localisation dbt |
|---|---|---|
| Bronze | Sources brutes (préservées, immuables) | `sources:` BigQuery dataset `raw` |
| Silver | Standardisation, types, déduplication, identité | `models/0_staging/` + `models/1_intermediate/` |
| Gold   | Modélisation dimensionnelle Kimball pour la consommation analytique | `models/2_marts/` |

Bronze + Silver + Gold pilotés en un unique projet dbt avec datasets cibles
distincts (`prod_staging`, `prod_intermediate`, `prod_core`, `prod_marts_<domain>`).
{% enddocs %}

{% docs kimball_overview %}
**Modélisation Kimball**

- Dimensions conformes dans `2_marts/core/` : `dim_dates`, `dim_customers`,
  `dim_products`, `dim_stores`, `dim_campaigns`.
- Tables de faits par domaine dans `2_marts/<domain>/` : `fct_sales`,
  `fct_marketing_engagement`, `fct_customer_consents`.
- Clés surrogate SHA-256 (macro `surrogate_key`) pour stabilité de PK.
- SCD type 2 via dbt `snapshots/`.
{% enddocs %}

{% docs naming_convention %}
**Convention de nommage**

- Sources : `<source>_<table>` (identifier conserve le nom BigQuery brut).
- Staging : `stg_<source>__<entity>`.
- Intermédiaire : `int_<domain>__<purpose>`.
- Marts core : `dim_<entity>`.
- Marts domaine : `fct_<entity>` ou `agg_<entity>`.
{% enddocs %}
