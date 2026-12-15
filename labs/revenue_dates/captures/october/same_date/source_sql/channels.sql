-- Join Standard Outputs
-- Select: ['__paid_revenue_marketing', '__paid_revenue_sales', 'session__sales_channel', 'metric_time__month']
-- Select: ['__paid_revenue_marketing', '__paid_revenue_sales', 'session__sales_channel', 'metric_time__month']
-- Aggregate Inputs for Simple Metrics
-- Compute Metrics via Expressions
-- Write to DataTable
SELECT
  DATE_TRUNC('month', orders_src_10000.session_date) AS metric_time__month
  , sessions_src_10000.sales_channel AS session__sales_channel
  , SUM(orders_src_10000.amount_eur) AS paid_revenue_marketing
  , SUM(orders_src_10000.amount_eur) AS paid_revenue_sales
FROM "benchmark"."main"."orders" orders_src_10000
LEFT OUTER JOIN
  "benchmark"."main"."sessions" sessions_src_10000
ON
  orders_src_10000.session_id = sessions_src_10000.session_id
GROUP BY
  DATE_TRUNC('month', orders_src_10000.session_date)
  , sessions_src_10000.sales_channel
