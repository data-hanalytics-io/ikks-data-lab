{#- ------------------------------------------------------------------
    Règles produit partagées avec `fct_sfcc_orders` (ikks-dbt-pipeline).
    Elles doivent rester identiques aux macros du même nom dans
    ikks-dbt-pipeline, sinon les marts ne se croisent plus.
   ------------------------------------------------------------------ -#}

{#- Genre catalogue depuis le code article : M -> MEN, X -> JUNIOR,
    sinon WOMEN. OTHER pour un code vide et les cartes cadeaux. -#}
{% macro product_gender_category(code_article) -%}
    case
        when {{ code_article }} is null
            or trim(cast({{ code_article }} as string)) = ''
            then 'OTHER'
        when upper(trim(cast({{ code_article }} as string))) in ('X096400', 'X096401', 'X096402')
            then 'OTHER'
        when upper(substr(trim(cast({{ code_article }} as string)), 1, 1)) = 'M'
            then 'MEN'
        when upper(substr(trim(cast({{ code_article }} as string)), 1, 1)) = 'X'
            then 'JUNIOR'
        else 'WOMEN'
    end
{%- endmacro %}


{#- Regroupement métier des collections. -#}
{% macro inetum_drop_season(is_permanent, flag_test_and_react) -%}
    case
        when {{ is_permanent }} = true          then 'PERMANENT'
        when {{ flag_test_and_react }} = '1'    then 'TEST & REACT 26'
        else 'SEASONAL'
    end
{%- endmacro %}
