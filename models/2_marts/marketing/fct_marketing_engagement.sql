{{ config(
    materialized = 'incremental',
    incremental_strategy = 'merge',
    unique_key = 'engagement_key',
    partition_by = {
        "field": "event_date",
        "data_type": "date",
        "granularity": "day"
    },
    cluster_by = ['channel'],
    tags = ['gold', 'mart', 'domain:marketing']
) }}

{# COUCHE GOLD / domaine marketing - engagement multicanal unifié.
   Union de :
     - stg_salesforce__email_engagement  (canal=email, source=salesforce)
     - stg_salesforce__sms_engagement    (canal=sms,   source=salesforce)
     - stg_numberly__reactions           (canal=email|sms selon canal_envoi)
   Grain : 1 ligne par événement.
#}

with sfdc_email as (
    select
        cast(id as string)                            as source_event_id,
        contact_point_id                              as source_contact_id,
        engagement_channel_action_id                  as source_action_id,
        'email'                                       as channel,
        engagement_action_reason_text                 as event_type,
        safe_cast(engagement_date_tm as timestamp)    as event_ts,
        'salesforce'                                  as source_system,
        _ingested_at,
        _dbt_invocation_id
    from {{ ref('stg_salesforce__email_engagement') }}
),

sfdc_sms as (
    select
        cast(id as string)                            as source_event_id,
        contact_point_id                              as source_contact_id,
        engagement_channel_action_id                  as source_action_id,
        'sms'                                         as channel,
        engagement_action_reason_text                 as event_type,
        safe_cast(engagement_date_tm as timestamp)    as event_ts,
        'salesforce'                                  as source_system,
        _ingested_at,
        _dbt_invocation_id
    from {{ ref('stg_salesforce__sms_engagement') }}
),

numberly_reactions as (
    select
        cast(id_envoi as string)                      as source_event_id,
        cast(id_client as string)                     as source_contact_id,
        cast(id_campagne as string)                   as source_action_id,
        canal_envoi                                   as channel,
        type_reaction                                 as event_type,
        date_reaction                                 as event_ts,
        'numberly'                                    as source_system,
        _ingested_at,
        _dbt_invocation_id
    from {{ ref('stg_numberly__reactions') }}
),

unioned as (
    select * from sfdc_email
    union all select * from sfdc_sms
    union all select * from numberly_reactions
),

filtered_raw as (
    select * from unioned
    {% if is_incremental() %}
        where event_ts > (
            select coalesce(max(event_ts), timestamp('1900-01-01'))
                 - interval {{ var('incremental_lookback_days') }} day
            from {{ this }}
        )
    {% endif %}
),

-- Dedupe sur (source_event_id, channel, source_system) car les sources
-- (notamment SFDC `id`) ne sont pas uniques (~123M doublons d'engagement_key
-- détectés sur le run précédent). On garde l'événement le plus récent par
-- `_ingested_at`. Sans ce dedupe le MERGE incrémental BQ plante avec
-- "UPDATE/MERGE must match at most one source row".
filtered as (
    select * except(_rn)
    from (
        select
            *,
            row_number() over (
                partition by source_event_id, channel, source_system
                order by _ingested_at desc nulls last, event_ts desc nulls last
            ) as _rn
        from filtered_raw
        where source_event_id is not null
    )
    where _rn = 1
)

select
    {{ surrogate_key(["source_event_id", "channel", "source_system"]) }}  as engagement_key,
    source_event_id,
    source_contact_id,
    source_action_id,
    channel,
    event_type,
    cast(event_ts as date)                                                as event_date,
    event_ts,
    source_system,
    _ingested_at,
    _dbt_invocation_id,
    current_timestamp()                                                   as fct_built_at
from filtered
