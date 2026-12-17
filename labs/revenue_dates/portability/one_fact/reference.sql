-- Join one date at a time. Never combine both date predicates in a single join.
with channels as (
    select distinct sales_channel from raw_sessions
), attributed as (
    select 'marketing' as metric, d.date_day, c.sales_channel, o.order_id, o.amount_eur
    from orders o
    join time_spine d on d.date_day = o.session_date
    join channels c on c.sales_channel = o.sales_channel
    union all
    select 'sales', d.date_day, c.sales_channel, o.order_id, o.amount_eur
    from orders o
    join time_spine d on d.date_day = o.order_date
    join channels c on c.sales_channel = o.sales_channel
)
select metric, strftime(date_day, '%Y-%m') as period,
       coalesce(sales_channel, 'All') as channel,
       list(order_id order by order_id) as ids, sum(amount_eur) as revenue
from attributed
group by grouping sets ((metric, period, sales_channel), (metric, period))
order by metric, period, channel
