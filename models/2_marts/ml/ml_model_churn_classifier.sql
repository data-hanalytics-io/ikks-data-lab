{{ config(
    materialized = 'view',
    tags = ['gold', 'mart', 'domain:ml', 'ml:training', 'ml:bqml', 'ml:churn'],
    pre_hook = "
      CREATE OR REPLACE MODEL `{{ this.database }}.{{ this.schema }}.bqml_churn_classifier`
      OPTIONS(
        model_type                = 'BOOSTED_TREE_CLASSIFIER',
        input_label_cols          = ['is_churned_in_window'],
        auto_class_weights        = TRUE,
        max_iterations            = 50,
        early_stop                = TRUE,
        data_split_method         = 'AUTO_SPLIT',
        enable_global_explain     = TRUE
      ) AS
      SELECT
        historical_orders,
        historical_revenue_eur,
        days_since_last_order_at_obs,
        customer_age_at_obs,
        avg_basket_value_at_obs,
        order_frequency_per_year_at_obs,
        country,
        marketing_optin_status,
        civilite_court,
        age_years,
        has_children_flag,
        language_code,
        is_churned_in_window
      FROM `{{ this.database }}.{{ this.schema }}.ml_features_churn`
      WHERE split = 'train'
        AND is_churned_in_window IS NOT NULL
    "
) }}

{# ------------------------------------------------------------------
   BQML MODEL TRAINING - prédiction de churn (BOOSTED_TREE_CLASSIFIER).

   ⚠️  Tag `ml:training` -> EXCLU du `dbt build` par défaut.
       Déclenchement manuel :
         dbt run --select ml_model_churn_classifier --target prod

   On utilise BOOSTED_TREE plutôt qu'AUTOML_CLASSIFIER : 100x moins cher
   (~minutes vs heures à ~22$/h) pour une précision souvent comparable.
   Pour passer à AUTOML, remplacer `BOOSTED_TREE_CLASSIFIER` par
   `AUTOML_CLASSIFIER` + ajouter `budget_hours = 1.0`.

   Le pre_hook crée/remplace le modèle BQML
   `<dataset>.bqml_churn_classifier`. La vue expose les métriques
   d'évaluation (ROC AUC, precision, recall).

   Consommation downstream :
     SELECT * FROM ML.PREDICT(
       MODEL `...bqml_churn_classifier`,
       (SELECT * FROM `...ml_features_churn` WHERE split = 'predict')
     )
   ------------------------------------------------------------------ #}

select *
from ml.evaluate(model `{{ this.database }}.{{ this.schema }}.bqml_churn_classifier`)
