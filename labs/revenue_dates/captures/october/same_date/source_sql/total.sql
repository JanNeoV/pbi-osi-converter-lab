-- Read Elements From Semantic Model 'orders'
-- Metric Time Dimension 'session_date'
-- Select: ['__paid_revenue_marketing', '__paid_revenue_sales']
-- Select: ['__paid_revenue_marketing', '__paid_revenue_sales']
-- Aggregate Inputs for Simple Metrics
-- Compute Metrics via Expressions
-- Write to DataTable
SELECT
  SUM(amount_eur) AS paid_revenue_marketing
  , SUM(amount_eur) AS paid_revenue_sales
FROM "benchmark"."main"."orders" orders_src_10000
