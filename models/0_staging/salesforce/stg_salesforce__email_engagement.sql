{{ config(
    materialized = 'view',
    tags = ['silver', 'staging', 'domain:marketing', 'source:salesforce', 'pii']
) }}

{# ------------------------------------------------------------------
   Couche SILVER / staging
   Source bronze : `{{ source('salesforce', 'email_engagement') }}`
   Règles : types castés (safe_cast), colonnes en snake_case,
            PII hashées (SHA-256), colonnes d'audit conservées.
   ------------------------------------------------------------------ #}

with source as (
    select * from {{ source('salesforce', 'email_engagement') }}
),

renamed as (
    select
        safe_cast(`Id` as int64) as id,
        nullif(regexp_replace(trim(cast(`BounceReasonText` as string)), r'\s+', ' '), '') as bounce_reason_text,
        nullif(regexp_replace(trim(cast(`BrowserModel` as string)), r'\s+', ' '), '') as browser_model,
        nullif(regexp_replace(trim(cast(`BrowserName` as string)), r'\s+', ' '), '') as browser_name,
        nullif(regexp_replace(trim(cast(`BulkEmailMessageId` as string)), r'\s+', ' '), '') as bulk_email_message_id,
        nullif(regexp_replace(trim(cast(`ComplaintSourceName` as string)), r'\s+', ' '), '') as complaint_source_name,
        nullif(regexp_replace(trim(cast(`ContactPointId` as string)), r'\s+', ' '), '') as contact_point_id,
        nullif(regexp_replace(trim(cast(`DataSourceId` as string)), r'\s+', ' '), '') as data_source_id,
        nullif(regexp_replace(trim(cast(`DataSourceObjectId` as string)), r'\s+', ' '), '') as data_source_object_id,
        nullif(regexp_replace(trim(cast(`DeviceModelName` as string)), r'\s+', ' '), '') as device_model_name,
        nullif(regexp_replace(trim(cast(`DeviceTypeText` as string)), r'\s+', ' '), '') as device_type_text,
        nullif(regexp_replace(trim(cast(`DigitalContentComponentId` as string)), r'\s+', ' '), '') as digital_content_component_id,
        nullif(regexp_replace(trim(cast(`EmailBounceType` as string)), r'\s+', ' '), '') as email_bounce_type,
        nullif(regexp_replace(trim(cast(`EmailClientModel` as string)), r'\s+', ' '), '') as email_client_model,
        nullif(regexp_replace(trim(cast(`EmailClientName` as string)), r'\s+', ' '), '') as email_client_name,
        nullif(regexp_replace(trim(cast(`EmailRecipientSendStatus` as string)), r'\s+', ' '), '') as email_recipient_send_status,
        nullif(regexp_replace(trim(cast(`EngagementActionReasonText` as string)), r'\s+', ' '), '') as engagement_action_reason_text,
        nullif(regexp_replace(trim(cast(`EngagementChannelId` as string)), r'\s+', ' '), '') as engagement_channel_id,
        nullif(regexp_replace(trim(cast(`EngagementChannelActionId` as string)), r'\s+', ' '), '') as engagement_channel_action_id,
        nullif(regexp_replace(trim(cast(`EngagementChannelTypeId` as string)), r'\s+', ' '), '') as engagement_channel_type_id,
        safe_cast(`EngagementDateTm` as timestamp) as engagement_date_tm,
        nullif(regexp_replace(trim(cast(`FlowElementRunId` as string)), r'\s+', ' '), '') as flow_element_run_id,
        nullif(regexp_replace(trim(cast(`IndividualId` as string)), r'\s+', ' '), '') as individual_id,
        to_hex(sha256(lower(trim(cast(`IPAddress` as string))))) as ipaddress_hash,
        nullif(regexp_replace(trim(cast(`LinkName` as string)), r'\s+', ' '), '') as link_name,
        nullif(regexp_replace(trim(cast(`LinkURL` as string)), r'\s+', ' '), '') as link_url,
        nullif(regexp_replace(trim(cast(`OSModelName` as string)), r'\s+', ' '), '') as osmodel_name,
        nullif(regexp_replace(trim(cast(`OSName` as string)), r'\s+', ' '), '') as osname,
        nullif(regexp_replace(trim(cast(`PersonalizationContentId` as string)), r'\s+', ' '), '') as personalization_content_id,
        nullif(regexp_replace(trim(cast(`PersonalizationRequestId` as string)), r'\s+', ' '), '') as personalization_request_id,
        nullif(regexp_replace(trim(cast(`RecipientMessageId` as string)), r'\s+', ' '), '') as recipient_message_id,
        nullif(regexp_replace(trim(cast(`ResolvedURL` as string)), r'\s+', ' '), '') as resolved_url,
        to_hex(sha256(lower(trim(cast(`SendtimeEmailAddress` as string))))) as sendtime_email_address_hash,
        nullif(regexp_replace(trim(cast(`UnsubscribeSourceText` as string)), r'\s+', ' '), '') as unsubscribe_source_text,
        to_hex(sha256(lower(trim(cast(`UserAgentText` as string))))) as user_agent_text_hash,
        to_hex(sha256(lower(trim(cast(`EmailAddress` as string))))) as email_address_hash,
        nullif(regexp_replace(trim(cast(`UPDATE__ACTION__` as string)), r'\s+', ' '), '') as update_action,
        -- Salesforce ne fournit pas d'_ingested_at côté source : on utilise
        -- engagement_date_tm comme proxy (comme stg_numberly__reactions le fait
        -- avec date_reaction). Pas idéal mais cohérent avec les autres sources
        -- event-sourced. À remplacer par un vrai _ingested_at si le loader
        -- Salesforce en expose un un jour.
        safe_cast(`EngagementDateTm` as timestamp) as _ingested_at,
        '{{ invocation_id }}' as _dbt_invocation_id,
        current_timestamp()   as _stg_loaded_at
    from source
)

select * from renamed
