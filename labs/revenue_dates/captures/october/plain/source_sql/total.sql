-- Read Elements From Semantic Model 'orders'
-- Metric Time Dimension 'order_date'
-- Select: ['__all_order_amount']
-- Select: ['__all_order_amount']
-- Aggregate Inputs for Simple Metrics
-- Compute Metrics via Expressions
-- Write to DataTable
SELECT
  SUM(amount_eur) AS all_order_amount
FROM "benchmark"."main"."orders" orders_src_10000
