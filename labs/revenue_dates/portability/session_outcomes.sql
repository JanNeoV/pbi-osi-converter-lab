-- Preserve visits without a paid order. Multiple orders convert a visit only once.
select s.session_id, s.session_date, s.sales_channel,
       case when p.session_id is null then 0 else 1 end as did_convert
from {{ ref('sessions') }} s
left join (select distinct session_id from {{ ref('orders') }}) p
  on p.session_id = s.session_id
where s.is_eligible
