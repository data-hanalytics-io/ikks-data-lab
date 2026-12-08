{{ config(
    materialized = 'ephemeral',
    tags = ['silver', 'intermediate', 'domain:web']
) }}

{# COUCHE SILVER / intermediate
   Attributs produit des SKU Cosmos, avec les mêmes noms, sources et
   règles de jointure que `fct_sfcc_orders` (ikks-dbt-pipeline) :
     - `dim_sfcc_products` : catalogue SFCC, jointure `product_id` = SKU
     - `dim_inetum__products` : cycle de vie et taxonomie Dotsoft,
       jointure sur le SKU sans `-OU`
     - stock entrepôt commun à J-1 (`WAREHOUSE`), même règle
     - image catalogue par article x coloris
   Valeurs actuelles, non historisées.
   Sortie utilisée par fct_cosmos_alerts et agg_cosmos_alerts_daily. #}

with cosmos_skus as (
    select distinct
        sku,
        ref_color,
        model_code,
        color_code,
        size_code,
        regexp_extract(sku, r'^(.+)-[^-]+-[^-]+$')     as article_code,
        regexp_replace(sku, r'-?OU-', '-')             as sku_inetum
    from {{ ref('stg_cosmos__subscriptions') }}
    where sku is not null
),

products as (
    select
        product_id,
        sku,
        master_product_id,
        ean,
        product_name,
        brand,
        color,
        size,
        season,
        product_form,
        primary_category,
        category_gender,
        category_line,
        category_family,
        gender_category
    from {{ source('pipeline_gold_web', 'dim_sfcc_products') }}
),

product_images as (
    select
        code_article,
        code_coloris,
        image_url
    from {{ source('pipeline_silver_staging', 'stg_sfcc__product_images_by_article') }}
),

inetum as (
    select
        sku,
        is_permanent,
        flag_test_and_react,
        lifecycle_status,
        lifecycle_status_sorted,
        lifecycle_order,
        lifecycle_age_months,
        lifecycle_management_mode,
        is_reconduit,
        coalesce(is_in_offer, false)                        as is_in_offer,
        dsc_code,
        dsc_end_date,
        cost                                                as unit_cost,
        retail_price,
        size_normalized,
        size_position_order,
        code_marque,
        brand_standardized,
        brand                                               as dotsoft_brand,
        libelle_coloris_commercial,
        product_type                                        as dotsoft_product_type,
        article_name,
        sector,
        activity,
        family                                              as dotsoft_family,
        gender_target,
        shape,
        sub_shape,
        creation_theme,
        originality,
        age_range,
        code_secteur_activite,
        code_activite,
        code_famille,
        code_genre,
        code_forme                                          as dotsoft_code_forme,
        code_sous_forme,
        code_theme_creation,
        code_originalite,
        code_gamme_age_groupe
    from {{ source('pipeline_gold_inetum', 'dim_inetum__products') }}
    where sku is not null
    qualify row_number() over (
        partition by sku
        order by product_key
    ) = 1
),

warehouse_stock as (
    select
        sku,
        sum(quantity)  as stock_entrepot_quantity,
        max(snap_date) as stock_entrepot_snap_date
    from {{ source('pipeline_gold_inetum', 'fct_inetum__inventory_snapshot_history') }}
    where
        snap_date = date_sub(current_date(), interval 1 day)
        and location_code = 'WAREHOUSE'
        and sku is not null
    group by sku
),

joined as (
    select
        c.sku,
        c.ref_color,
        c.model_code,
        c.color_code,
        c.size_code,
        p.product_id,
        coalesce(p.master_product_id, c.article_code)        as master_product_id,
        p.ean,
        p.product_name,
        p.brand,
        p.color,
        p.size,
        p.season,
        p.product_form,
        p.primary_category,
        p.category_gender,
        p.category_line,
        p.category_family,
        coalesce(
            p.gender_category,
            {{ product_gender_category('c.article_code') }}
        )                                                    as gender_category,
        d.is_permanent,
        d.flag_test_and_react,
        {{ inetum_drop_season('d.is_permanent', 'd.flag_test_and_react') }} as drop_season,
        d.lifecycle_status,
        d.lifecycle_status_sorted,
        d.lifecycle_order,
        d.lifecycle_age_months,
        d.lifecycle_management_mode,
        d.is_reconduit,
        d.is_in_offer,
        d.dsc_code,
        d.dsc_end_date,
        d.unit_cost,
        d.retail_price,
        d.size_normalized,
        d.size_position_order,
        d.code_marque,
        d.brand_standardized,
        d.dotsoft_brand,
        d.libelle_coloris_commercial,
        d.dotsoft_product_type,
        d.article_name,
        d.sector,
        d.activity,
        d.dotsoft_family                                     as family,
        d.dotsoft_family,
        d.gender_target,
        d.shape,
        d.sub_shape,
        d.sub_shape                                          as subshape,
        d.creation_theme,
        d.originality,
        d.age_range,
        d.code_secteur_activite,
        d.code_activite,
        d.code_famille,
        d.code_genre,
        d.dotsoft_code_forme,
        d.code_sous_forme,
        d.code_theme_creation,
        d.code_originalite,
        d.code_gamme_age_groupe,
        img.image_url                                        as product_image_url,
        if(
            (select count(*) from warehouse_stock) > 0,
            coalesce(ws.stock_entrepot_quantity, 0),
            null
        )                                                    as stock_entrepot_quantity,
        (select max(stock_entrepot_snap_date) from warehouse_stock) as stock_entrepot_snap_date
    from cosmos_skus as c
    left join products as p
        on c.sku = p.product_id
    left join inetum as d
        on c.sku_inetum = d.sku
    left join warehouse_stock as ws
        on c.sku_inetum = ws.sku
    left join product_images as img
        on regexp_replace(upper(trim(coalesce(p.master_product_id, c.article_code))), r'-?OU$', '') = img.code_article
        and c.color_code = img.code_coloris
)

select * from joined
