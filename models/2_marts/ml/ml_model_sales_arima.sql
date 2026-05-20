{{ config(
    materialized = 'view',
    tags = ['gold', 'mart', 'domain:ml', 'ml:training', 'ml:bqml', 'ml:sales_forecast'],
    pre_hook = "
      CREATE OR REPLACE MODEL `{{ this.database }}.{{ this.schema }}.bqml_sales_forecast_arima`
      OPTIONS(
        model_type        = 'ARIMA_PLUS',
        time_series_timestamp_col = 'ds',
        time_series_data_col      = 'y',
        time_series_id_col        = 'series_id',
        horizon                   = {{ var('ml_forecast_horizon_days') }},
        auto_arima                = TRUE,
        data_frequency            = 'AUTO_FREQUENCY',
        decompose_time_series     = TRUE,
        holiday_region            = 'FR'
      ) AS
      SELECT ds, y, series_id
      FROM `{{ this.database }}.{{ this.schema }}.ml_features_sales_forecast`
    "
) }}

{# ------------------------------------------------------------------
   BQML MODEL TRAINING - prévision de ventes (ARIMA_PLUS).

   ⚠️  Tag `ml:training` -> EXCLU du `dbt build` par défaut (cf. selectors.yml).
       À déclencher manuellement :
         dbt run --select ml_model_sales_arima --target prod

   Coût : modeste (ARIMA_PLUS est rapide). Quelques minutes par série.

   Le pre_hook crée/remplace le modèle BQML
   `<dataset>.bqml_sales_forecast_arima`. La vue retournée expose
   les métriques d'évaluation pour monitoring.

   Consommation downstream :
     SELECT * FROM ML.FORECAST(MODEL `...bqml_sales_forecast_arima`,
                                STRUCT(90 AS horizon, 0.95 AS confidence_level))
   ------------------------------------------------------------------ #}

select
    series_id,
    arima_order,
    aic,
    has_drift,
    log_likelihood,
    variance
from ml.evaluate(model `{{ this.database }}.{{ this.schema }}.bqml_sales_forecast_arima`)
