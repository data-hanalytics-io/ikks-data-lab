{{ config(
    materialized = 'table',
    tags = ['gold', 'core', 'conformed_dim'],
    cluster_by = ['customer_key'],
    partition_by = {
        "field": "first_seen_date",
        "data_type": "date",
        "granularity": "month"
    }
) }}

{# ------------------------------------------------------------------
   COUCHE GOLD / CORE - dimension client conforme (Kimball)
   Source : stg_dotsoft__consommateurs (référentiel POS).
   PII : email/téléphone/nom déjà hashés en SHA-256 au staging.
   Grain : 1 ligne par `id_client` Dotsoft.
   ------------------------------------------------------------------ #}

with consommateurs as (
    select * from {{ ref('stg_dotsoft__consommateurs') }}
),

-- `id_client` n'est pas garanti unique côté Dotsoft (cf. test source
-- unique_stg_dotsoft__consommateurs_id_client : ~426k doublons). On
-- garde la version la plus récente par `d_modification_compte` (fallback
-- `d_creation_compte` si NULL).
deduped as (
    select
        *,
        row_number() over (
            partition by id_client
            order by coalesce(d_modification_compte, d_creation_compte) desc nulls last,
                     _ingested_at desc
        ) as _rn
    from consommateurs
    where id_client is not null
),

final as (
    select
        {{ surrogate_key(["id_client"]) }}              as customer_key,
        id_client                                       as dotsoft_customer_id,

        email_hash,
        nom_hash,
        prenom_hash,
        tel_mobile_hash,
        tel_fixe_hash,
        adresse1_hash,

        civilite_court,
        civilite_long,
        segment,
        cp                                              as postal_code,
        ville                                           as city,
        departement                                     as department,
        pays                                            as country,
        langue_communication                            as language_code,

        cast(d_naissance as date)                       as birth_date,
        date_diff(current_date(), cast(d_naissance as date), year)  as age_years,
        a_enfant                                        as has_children_flag,

        sms_valide,
        email_invalide,
        adresse_valide,

        consentement_email,
        consentement_email_date,
        consentement_sms,
        consentement_sms_date,
        consentement_postal,
        consentement_postal_date,

        case
            when consentement_email = 1 and consentement_sms = 1 then 'both'
            when consentement_email = 1                          then 'email_only'
            when consentement_sms = 1                            then 'sms_only'
            else 'none'
        end                                             as marketing_optin_status,

        code_client_eshop,
        code_client_pos,
        code_compte_fidelite,
        top_eshop,
        id_magasin_origine,
        id_magasin_appartenance,

        cast(d_creation_compte as date)                 as first_seen_date,
        d_creation_compte                               as created_ts,
        d_modification_compte                           as updated_ts,

        current_timestamp()                             as dim_built_at
    from deduped
    where _rn = 1
)

select * from final
