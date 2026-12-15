-- Alternative input. Both reports use the same filtered order rows.
select o.*, s.session_date
from raw_orders o join raw_sessions s on o.session_id = s.session_id
where o.order_date < DATE '2026-03-01'
  and o.order_status = 'paid'
  and s.is_eligible
  and s.session_date >= DATE '2026-01-01'
  and s.session_date < DATE '2026-03-01'
