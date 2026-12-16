select strftime(c.date_day, '%Y-%m') as period, s.sales_channel,
       sum(f.amount_eur) as revenue
from by_visit f
join time_spine c on c.date_day = f.session_date
join sessions s on s.session_id = f.session_id
group by 1, 2 order by 1, 2
