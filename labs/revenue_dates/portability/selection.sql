-- The caller passes the two selection flags. This models only the two known options.
-- The inner query has already calculated revenue and rate for the requested period.
with options(rate_chosen, revenue_chosen) as (
  values (false, false), (true, false), (false, true), (true, true)
)
select rate_chosen, revenue_chosen,
       case when revenue_chosen and not rate_chosen
            then paid_revenue_marketing else conversion_rate end as selected_value,
       case when revenue_chosen and not rate_chosen
            then 'EUR' else 'ratio' end as unit
from options cross join metric_values
order by rate_chosen, revenue_chosen
