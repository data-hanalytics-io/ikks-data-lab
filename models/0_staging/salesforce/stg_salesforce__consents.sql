{{ config(
    materialized = 'view',
    tags = ['silver', 'staging', 'domain:marketing', 'source:salesforce', 'pii']
) }}

{# ------------------------------------------------------------------
   Couche SILVER / staging
   Source bronze : `{{ source('salesforce', 'consents') }}`
   Règles : types castés (safe_cast), colonnes en snake_case,
            PII hashées (SHA-256), colonnes d'audit conservées.
   ------------------------------------------------------------------ #}

with source as (
    select * from {{ source('salesforce', 'consents') }}
),

renamed as (
    select
        safe_cast(`Id` as int64) as id,
        nullif(regexp_replace(trim(cast(`CommunicationSubscriptionConsent` as string)), r'\s+', ' '), '') as communication_subscription_consent,
        to_hex(sha256(lower(trim(cast(`EmailAddress` as string))))) as email_address_hash,
        nullif(regexp_replace(trim(cast(`UPDATE__ACTION__` as string)), r'\s+', ' '), '') as update_action,
        '{{ invocation_id }}' as _dbt_invocation_id,
        current_timestamp()   as _stg_loaded_at
    from source
)

select * from renamed
