{{ config(
    materialized = 'view',
    tags = ['gold', 'mart', 'domain:ml', 'ml:training', 'ml:bqml', 'ml:next_purchase'],
    pre_hook = "
      CREATE OR REPLACE MODEL `{{ this.database }}.{{ this.schema }}.bqml_next_purchase_regressor`
      OPTIONS(
        model_type            = 'BOOSTED_TREE_REGRESSOR',
        input_label_cols      = ['label_days_until_next_purchase'],
        max_iterations        = 50,
        early_stop            = TRUE,
        data_split_method     = 'AUTO_SPLIT',
        enable_global_explain = TRUE
      ) AS
      SELECT
        purchase_seq,
        total_purchases,
        days_since_prev_purchase,
        cumulative_revenue_at_obs,
        last_basket_value,
        country,
        marketing_optin_status,
        age_years,
        civilite_court,
        has_children_flag,
        store_banner,
        store_channel,
        store_region,
        obs_month,
        obs_dow,
        label_days_until_next_purchase
      FROM `{{ this.database }}.{{ this.schema }}.ml_features_next_purchase`
      WHERE split = 'train'
        AND label_days_until_next_purchase IS NOT NULL
    "
) }}

{# ------------------------------------------------------------------
   BQML MODEL TRAINING - prédiction délai jusqu'au prochain achat
   (BOOSTED_TREE_REGRESSOR).

   ⚠️  Tag `ml:training` -> EXCLU du `dbt build` par défaut.
       Déclenchement manuel :
         dbt run --select ml_model_next_purchase_regressor --target prod

   Cible : nombre de jours entre l'achat N et l'achat N+1, par client.
   Permet d'activer du marketing time-sensitive (envoi d'une promo
   juste avant la fenêtre de rachat prédite).

   Consommation downstream :
     SELECT * FROM ML.PREDICT(
       MODEL `...bqml_next_purchase_regressor`,
       (SELECT * FROM `...ml_features_next_purchase` WHERE split = 'predict')
     )
   ------------------------------------------------------------------ #}

select *
from ml.evaluate(model `{{ this.database }}.{{ this.schema }}.bqml_next_purchase_regressor`)
