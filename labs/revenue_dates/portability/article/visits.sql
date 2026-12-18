-- session_outcomes gives one row per eligible visit via the distinct LEFT JOIN.
-- This second calculation starts afresh from every eligible visit.
create view independent as
select s.session_id, s.session_date, s.sales_channel,
       exists (select 1 from orders o where o.session_id = s.session_id) as has_paid
from sessions s where s.is_eligible;

create view flags as
select v.*, i.has_paid::integer as did_convert_exists,
       coalesce(p.paid_orders, 0) as paid_orders, coalesce(p.eur, 0) as eur
from session_outcomes v
full join independent i using (session_id, session_date, sales_channel)
left join (
    select session_id, count(*) as paid_orders, sum(amount_eur) as eur
    from orders group by session_id
) p using (session_id);

-- Roll orders back to the visit month, even for the 1 February order.
create view rates as
with visits as (
    select strftime(session_date, '%Y-%m') as visit_month, sales_channel,
           count(*) as visits, sum(did_convert) as converted, avg(did_convert) as rate_join
    from session_outcomes group by rollup (visit_month, sales_channel)
), cross_check as (
    select strftime(session_date, '%Y-%m') as visit_month, sales_channel,
           count(*) as visits_exists, countif(has_paid) / count(*) as rate_exists
    from independent group by rollup (visit_month, sales_channel)
), paid as (
    select strftime(o.session_date, '%Y-%m') as visit_month, s.sales_channel,
           count(*) as paid_orders, sum(o.amount_eur) as eur,
           count(distinct o.session_id) as visible
    from orders o join sessions s using (session_id)
    group by rollup (visit_month, sales_channel)
)
select v.*, c.visits_exists, c.rate_exists, coalesce(p.paid_orders, 0) as paid_orders,
       coalesce(p.eur, 0) as eur, coalesce(p.visible, 0) as visible,
       -- Deliberate error. The filtered view alone cannot supply the denominator.
       case when v.visit_month is null then (
           select count(distinct session_id) filter (where order_status = 'paid')
                  / count(distinct session_id) from orders
       ) end as wrong_visible_rate,
       coalesce(p.paid_orders, 0) / v.visits as orders_per_visit
from visits v
left join cross_check c on (v.visit_month, v.sales_channel) is not distinct from
                            (c.visit_month, c.sales_channel)
left join paid p on (v.visit_month, v.sales_channel) is not distinct from
                          (p.visit_month, p.sales_channel);

-- Aggregate visits and purchases separately. Vary only the date used for purchases.
create macro daily(use_visit_date) as table
with v as (
    select session_date as day_key, sales_channel, count(*) as visits
    from sessions where is_eligible group by 1, 2
), p as (
    select if(use_visit_date, o.session_date, o.order_date) as day_key,
           s.sales_channel, count(*) as paid_orders, sum(o.amount_eur) as eur
    from orders o join sessions s using (session_id) group by 1, 2
)
select day_key, sales_channel, coalesce(visits, 0) as visits,
       coalesce(paid_orders, 0) as paid_orders, coalesce(eur, 0) as eur
from v full outer join p using (day_key, sales_channel);
