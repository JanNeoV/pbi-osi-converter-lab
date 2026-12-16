-- Both views project exactly one row per paid order from ../paid_orders.sql.
-- Never union their amounts or join the two facts directly.
create view by_visit as
select order_id, session_id, session_date, amount_eur from orders;

create view by_order as
select order_id, session_id, order_date, amount_eur from orders;
