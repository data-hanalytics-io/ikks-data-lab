{{ config(
    materialized = 'table',
    tags = ['gold', 'core', 'conformed_dim']
) }}

{# Calendar dimension - self-contained (no external macro dependency).
   Covers var('start_date') -> today + 5 years. #}

with bounds as (
    select
        date(cast('{{ var('start_date') }}' as date))   as start_date,
        date_add(current_date(), interval 5 year)       as end_date
),

dates as (
    select
        date_add(b.start_date, interval offset day) as date_day
    from bounds b,
         unnest(generate_array(0, date_diff(b.end_date, b.start_date, day))) as offset
)

select
    date_day                                      as date_key,
    date_day                                      as full_date,

    extract(year      from date_day)              as year_number,
    extract(quarter   from date_day)              as quarter_number,
    extract(month     from date_day)              as month_number,
    format_date('%Y-%m', date_day)                as month_key,
    format_date('%B',    date_day)                as month_name,

    extract(isoweek   from date_day)              as iso_week_number,
    extract(dayofweek from date_day)              as day_of_week,
    format_date('%A',  date_day)                  as day_name,
    extract(day       from date_day)              as day_of_month,

    case
        when extract(dayofweek from date_day) in (1, 7) then true
        else false
    end                                           as is_weekend,

    last_day(date_day, month)                     as last_day_of_month,
    date_diff(date_day, current_date(), day)      as days_until_today
from dates
