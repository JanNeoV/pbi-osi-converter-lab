-- Read Elements From Semantic Model 'orders'
-- Metric Time Dimension 'session_date'
-- Select: ['__paid_revenue_marketing', '__paid_revenue_sales', 'order__sales_channel', 'metric_time__month']
-- Select: ['__paid_revenue_marketing', '__paid_revenue_sales', 'order__sales_channel', 'metric_time__month']
-- Aggregate Inputs for Simple Metrics
-- Compute Metrics via Expressions
-- Write to DataTable
SELECT
  DATE_TRUNC('month', session_date) AS metric_time__month
  , sales_channel AS order__sales_channel
  , SUM(amount_eur) AS paid_revenue_marketing
  , SUM(amount_eur) AS paid_revenue_sales
FROM "benchmark"."main"."orders" orders_src_10000
GROUP BY
  DATE_TRUNC('month', session_date)
  , sales_channel
