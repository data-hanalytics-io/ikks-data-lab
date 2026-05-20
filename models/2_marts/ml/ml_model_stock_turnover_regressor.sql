{{ config(
    materialized = 'view',
    tags = ['gold', 'mart', 'domain:ml', 'ml:training', 'ml:bqml', 'ml:stock_turnover'],
    pre_hook = "
      CREATE OR REPLACE MODEL `{{ this.database }}.{{ this.schema }}.bqml_stock_turnover_regressor`
      OPTIONS(
        model_type            = 'BOOSTED_TREE_REGRESSOR',
        input_label_cols      = ['label_units_sold_next_30d'],
        max_iterations        = 50,
        early_stop            = TRUE,
        data_split_method     = 'AUTO_SPLIT',
        enable_global_explain = TRUE
      ) AS
      SELECT
        units_sold_30d_before_obs,
        units_sold_60d_before_obs,
        units_sold_180d_before_obs,
        units_returned_30d_before_obs,
        return_rate_30d,
        velocity_trend_60v30,
        brand,
        family,
        gender_target,
        season,
        activity,
        obs_month,
        obs_quarter,
        label_units_sold_next_30d
      FROM `{{ this.database }}.{{ this.schema }}.ml_features_stock_turnover`
      WHERE split = 'train'
        AND label_units_sold_next_30d IS NOT NULL
    "
) }}

{# ------------------------------------------------------------------
   BQML MODEL TRAINING - prédiction d'écoulement stock 30j
   (BOOSTED_TREE_REGRESSOR).

   ⚠️  Tag `ml:training` -> EXCLU du `dbt build` par défaut.
       Déclenchement manuel :
         dbt run --select ml_model_stock_turnover_regressor --target prod

   Cible : units_sold dans les 30 jours suivant l'observation, par
   produit. Proxy de la rotation stock - à enrichir avec un vrai
   inventory_snapshot quand Dotsoft expose les stocks.

   Consommation downstream :
     SELECT * FROM ML.PREDICT(
       MODEL `...bqml_stock_turnover_regressor`,
       (SELECT * FROM `...ml_features_stock_turnover` WHERE split = 'predict')
     )
   ------------------------------------------------------------------ #}

select *
from ml.evaluate(model `{{ this.database }}.{{ this.schema }}.bqml_stock_turnover_regressor`)
