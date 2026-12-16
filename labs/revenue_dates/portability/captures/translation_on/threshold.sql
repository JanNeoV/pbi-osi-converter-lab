select 'January' as period, CASE WHEN COALESCE(SUM(Orders.amount_eur), 0) >= 200 THEN 1 ELSE 0 END as hit from orders where month(order_date) = 1
union all
select 'February', CASE WHEN COALESCE(SUM(Orders.amount_eur), 0) >= 200 THEN 1 ELSE 0 END from orders where month(order_date) = 2
union all
select 'Empty', CASE WHEN COALESCE(SUM(Orders.amount_eur), 0) >= 200 THEN 1 ELSE 0 END from orders where false
