{{ config(
    materialized = 'table',
    tags = ['gold', 'core', 'conformed_dim'],
    cluster_by = ['product_key']
) }}

{# COUCHE GOLD / CORE - dimension produit conforme.
   Source : stg_dotsoft__articles. Grain : 1 ligne par `code_rct`.

   Stratégie de rafraîchissement :
   1. On récupère uniquement la PARTITION D'INGESTION LA PLUS RECENTE
      disponible dans le staging (typiquement J-1, ou J-2 si l'ingestion
      du jour est en retard). Ça évite de scanner les snapshots Dotsoft
      historiques (référentiel quotidien => volumétrie cumulative).
   2. On déduppe `code_rct` au cas où plusieurs lignes coexistent
      dans cette même partition (cf. _dotsoft__sources.yml : code_rct
      n'est pas garanti unique côté source). #}

with articles as (
    select * from {{ ref('stg_dotsoft__articles') }}
),

-- Date d'ingestion la plus récente disponible. Calcul peu coûteux car le
-- staging est déjà borné à une fenêtre de 2 jours via partition pruning.
latest_partition as (
    select max(date(_ingested_at)) as max_ingested_date
    from articles
),

-- Filtre à la dernière partition + dédoublonnage `code_rct` en un seul pass.
latest_snapshot as (
    select a.*
    from articles a
    inner join latest_partition lp
        on date(a._ingested_at) = lp.max_ingested_date
    qualify row_number() over (
        partition by a.code_rct
        order by a._ingested_at desc
    ) = 1
),

final as (
    select
        {{ surrogate_key(["code_rct"]) }}        as product_key,
        code_rct,
        code_article,
        code_taille,
        code_coloris,
        libelle_coloris_commercial,

        libelle_produit                          as product_name,
        libelle_article                          as article_name,
        libelle_type_produit                     as product_type,

        code_marque,
        libelle_marque                           as brand,
        code_secteur_activite,
        libelle_secteur_activite                 as sector,
        code_activite,
        libelle_activite                         as activity,
        code_famille,
        libelle_famille                          as family,
        code_genre,
        libelle_genre                            as gender_target,
        code_forme,
        libelle_forme                            as shape,
        code_sous_forme,
        libelle_sous_forme                       as sub_shape,
        code_theme_creation,
        libelle_theme_creation                   as creation_theme,
        code_originalite,
        libelle_originalite                      as originality,
        code_gamme_age_groupe,
        libelle_gamme_age_groupe                 as age_range,
        code_saison,
        libelle_saison                           as season,

        ca_non_article                           as non_article_revenue_flag,

        current_timestamp()                      as dim_built_at
    from latest_snapshot
)

select * from final
