{{ config(
    materialized = 'table',
    tags = ['gold', 'core', 'conformed_dim'],
    cluster_by = ['campaign_key']
) }}

{# COUCHE GOLD / CORE - dimension campagne commerciale conforme.
   Source : stg_dotsoft__campagnes_commerciale + stg_numberly__campagnes_commerciales.
   Grain : 1 ligne par campagne commerciale (Dotsoft) ou code (Numberly).
   Les deux référentiels coexistent : on les union via `source_system`. #}

with dotsoft_campaigns as (
    select
        code_campagne_commerciale                   as campaign_business_id,
        libelle_campagne_commerciale                as campaign_name,
        cast(date_debut as date)                    as start_date,
        cast(date_fin as date)                      as end_date,
        nb_boutiques_participantes                  as participating_stores_count,
        code_ean                                    as ean_code,
        code_promo_wes                              as promo_code,
        'dotsoft'                                   as source_system,
        _ingested_at
    from {{ ref('stg_dotsoft__campagnes_commerciale') }}
),

numberly_campaigns as (
    select
        cast(code_campagne_commerciale as string)   as campaign_business_id,
        libelle_campagne                            as campaign_name,
        date_debut                                  as start_date,
        date_fin                                    as end_date,
        cast(null as int64)                         as participating_stores_count,
        cast(null as string)                        as ean_code,
        cast(null as string)                        as promo_code,
        'numberly'                                  as source_system,
        _ingested_at
    from {{ ref('stg_numberly__campagnes_commerciales') }}
),

unioned as (
    select * from dotsoft_campaigns
    union all
    select * from numberly_campaigns
),

-- (`campaign_business_id`, `source_system`) n'est pas garanti unique :
-- on a vu ~2 doublons côté Numberly (cf. test source
-- unique_stg_numberly__campagnes_commerciales_code_campagne_commerciale).
-- On garde la version la plus récente par `_ingested_at`.
deduped as (
    select
        *,
        row_number() over (
            partition by campaign_business_id, source_system
            order by _ingested_at desc nulls last
        ) as _rn
    from unioned
    where campaign_business_id is not null
),

final as (
    select
        {{ surrogate_key(["campaign_business_id", "source_system"]) }}  as campaign_key,
        campaign_business_id,
        source_system,
        campaign_name,
        start_date,
        end_date,
        participating_stores_count,
        ean_code,
        promo_code,
        case
            when end_date is null                                  then 'evergreen'
            when end_date < current_date()                         then 'completed'
            when start_date is null or start_date > current_date() then 'planned'
            else 'active'
        end                                                       as campaign_status,
        current_timestamp()                                       as dim_built_at
    from deduped
    where _rn = 1
)

select * from final
