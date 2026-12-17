-- One row per eligible paid order. Keep the two dates and the visit channel.
select
    o.order_id, o.session_id, s.session_date, o.order_date,
    s.sales_channel, o.amount_eur
from raw_orders o
join raw_sessions s on s.session_id = o.session_id
where o.order_date < date '2026-03-01'
  and o.order_status = 'paid'
  and s.is_eligible
  and s.session_date >= date '2026-01-01'
  and s.session_date < date '2026-03-01'
