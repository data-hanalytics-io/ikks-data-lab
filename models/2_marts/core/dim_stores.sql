{{ config(
    materialized = 'table',
    tags = ['gold', 'core', 'conformed_dim'],
    cluster_by = ['store_key']
) }}

{# COUCHE GOLD / CORE - dimension magasin conforme.
   Source : stg_dotsoft__magasin. Grain : 1 ligne par `code_magasin`. #}

with magasin as (
    select * from {{ ref('stg_dotsoft__magasin') }}
),

deduped as (
    select
        *,
        row_number() over (partition by code_magasin order by _ingested_at desc) as _rn
    from magasin
),

final as (
    select
        {{ surrogate_key(["code_magasin"]) }}    as store_key,
        code_magasin,
        nom_boutique                             as store_name,
        statut_boutique                          as store_status,
        groupe                                   as store_group,
        entite_distribution                      as distribution_entity,
        enseigne                                 as banner,
        pays                                     as country,
        region,
        grande_region                            as macro_region,
        canal_de_vente                           as sales_channel,
        code_postal                              as postal_code,
        ville                                    as city,
        ouverture_dominical                      as sunday_opening_flag,
        horaire_ouverture                        as opening_hours,
        code_langue                              as language_code,

        date_ouverture                           as opening_date,
        date_fermeture                           as closing_date,
        case
            when date_fermeture is null
                 or date_fermeture > current_date() then 'open'
            else 'closed'
        end                                      as lifecycle_status,

        current_timestamp()                      as dim_built_at
    from deduped
    where _rn = 1
)

select * from final
