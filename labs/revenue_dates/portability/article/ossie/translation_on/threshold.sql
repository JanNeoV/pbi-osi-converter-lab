select 'January' as period, count(*) as paid_orders, sum(amount_eur) as eur,
       CASE WHEN COALESCE(SUM(Orders.amount_eur), 0) >= 200 THEN 1 ELSE 0 END as hit
from orders where date_trunc('month', order_date) = date '2026-01-01'
union all
select 'February' as period, count(*) as paid_orders, sum(amount_eur) as eur,
       CASE WHEN COALESCE(SUM(Orders.amount_eur), 0) >= 200 THEN 1 ELSE 0 END as hit
from orders where date_trunc('month', order_date) = date '2026-02-01'
union all
select 'Empty' as period, count(*) as paid_orders, sum(amount_eur) as eur,
       CASE WHEN COALESCE(SUM(Orders.amount_eur), 0) >= 200 THEN 1 ELSE 0 END as hit
from orders where false
