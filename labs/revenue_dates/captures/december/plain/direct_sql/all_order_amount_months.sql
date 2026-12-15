-- Read Elements From Semantic Model 'orders'
-- Metric Time Dimension 'order_date'
-- Select: ['__all_order_amount', 'metric_time__month']
-- Select: ['__all_order_amount', 'metric_time__month']
-- Aggregate Inputs for Simple Metrics
-- Compute Metrics via Expressions
-- Write to DataTable
SELECT
  DATE_TRUNC('month', order_date) AS metric_time__month
  , SUM(amount_eur) AS all_order_amount
FROM "benchmark"."main"."orders" orders_src_10000
GROUP BY
  DATE_TRUNC('month', order_date)
