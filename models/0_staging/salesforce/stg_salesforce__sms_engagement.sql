{{ config(
    materialized = 'view',
    tags = ['silver', 'staging', 'domain:marketing', 'source:salesforce', 'pii']
) }}

{# ------------------------------------------------------------------
   Couche SILVER / staging
   Source bronze : `{{ source('salesforce', 'sms_engagement') }}`
   Règles : types castés (safe_cast), colonnes en snake_case,
            PII hashées (SHA-256), colonnes d'audit conservées.
   ------------------------------------------------------------------ #}

with source as (
    select * from {{ source('salesforce', 'sms_engagement') }}
),

renamed as (
    select
        safe_cast(`Id` as int64) as id,
        nullif(regexp_replace(trim(cast(`BulkMessageId` as string)), r'\s+', ' '), '') as bulk_message_id,
        nullif(regexp_replace(trim(cast(`ContactPointId` as string)), r'\s+', ' '), '') as contact_point_id,
        nullif(regexp_replace(trim(cast(`DataSourceId` as string)), r'\s+', ' '), '') as data_source_id,
        nullif(regexp_replace(trim(cast(`DataSourceObjectId` as string)), r'\s+', ' '), '') as data_source_object_id,
        nullif(regexp_replace(trim(cast(`EngagementActionReasonText` as string)), r'\s+', ' '), '') as engagement_action_reason_text,
        nullif(regexp_replace(trim(cast(`EngagementChannelId` as string)), r'\s+', ' '), '') as engagement_channel_id,
        nullif(regexp_replace(trim(cast(`EngagementChannelActionId` as string)), r'\s+', ' '), '') as engagement_channel_action_id,
        nullif(regexp_replace(trim(cast(`EngagementChannelTypeId` as string)), r'\s+', ' '), '') as engagement_channel_type_id,
        safe_cast(`EngagementDateTm` as timestamp) as engagement_date_tm,
        nullif(regexp_replace(trim(cast(`ErrorMessageText` as string)), r'\s+', ' '), '') as error_message_text,
        nullif(regexp_replace(trim(cast(`FlowElementRunId` as string)), r'\s+', ' '), '') as flow_element_run_id,
        nullif(regexp_replace(trim(cast(`IndividualId` as string)), r'\s+', ' '), '') as individual_id,
        nullif(regexp_replace(trim(cast(`KeywordText` as string)), r'\s+', ' '), '') as keyword_text,
        nullif(regexp_replace(trim(cast(`LinkName` as string)), r'\s+', ' '), '') as link_name,
        nullif(regexp_replace(trim(cast(`LinkURL` as string)), r'\s+', ' '), '') as link_url,
        to_hex(sha256(lower(trim(cast(`MessageText` as string))))) as message_text_hash,
        nullif(regexp_replace(trim(cast(`MessageRecipientSendStatus` as string)), r'\s+', ' '), '') as message_recipient_send_status,
        nullif(regexp_replace(trim(cast(`MessageSegmentNumber` as string)), r'\s+', ' '), '') as message_segment_number,
        nullif(regexp_replace(trim(cast(`MessageSegmentTotalCount` as string)), r'\s+', ' '), '') as message_segment_total_count,
        nullif(regexp_replace(trim(cast(`MessagingErrorCode` as string)), r'\s+', ' '), '') as messaging_error_code,
        nullif(regexp_replace(trim(cast(`RecipientMessageId` as string)), r'\s+', ' '), '') as recipient_message_id,
        nullif(regexp_replace(trim(cast(`ResolvedURL` as string)), r'\s+', ' '), '') as resolved_url,
        nullif(regexp_replace(trim(cast(`SendClassificationId` as string)), r'\s+', ' '), '') as send_classification_id,
        to_hex(sha256(regexp_replace(coalesce(cast(`SendTimePhoneNumber` as string), ''), r'\\D', ''))) as send_time_phone_number_hash,
        nullif(regexp_replace(trim(cast(`SenderCode` as string)), r'\s+', ' '), '') as sender_code,
        nullif(regexp_replace(trim(cast(`UnsubscribeReasonText` as string)), r'\s+', ' '), '') as unsubscribe_reason_text,
        nullif(regexp_replace(trim(cast(`UnsubscribeSourceName` as string)), r'\s+', ' '), '') as unsubscribe_source_name,
        to_hex(sha256(lower(trim(cast(`UserAgentText` as string))))) as user_agent_text_hash,
        nullif(regexp_replace(trim(cast(`UPDATE__ACTION__` as string)), r'\s+', ' '), '') as update_action,
        -- Cf. stg_salesforce__email_engagement : Salesforce ne fournit pas
        -- d'_ingested_at. On utilise engagement_date_tm comme proxy.
        safe_cast(`EngagementDateTm` as timestamp) as _ingested_at,
        '{{ invocation_id }}' as _dbt_invocation_id,
        current_timestamp()   as _stg_loaded_at
    from source
)

select * from renamed
