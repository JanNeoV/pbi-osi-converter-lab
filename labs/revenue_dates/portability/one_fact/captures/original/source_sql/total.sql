-- Combine Aggregated Outputs
-- Write to DataTable
WITH rss_10001_cte AS (
  -- Read Elements From Semantic Model 'orders'
  SELECT
    amount_eur AS __paid_revenue_marketing
    , amount_eur AS __paid_revenue_sales
  FROM "benchmark"."main"."orders" orders_src_10000
)

SELECT
  MAX(subq_5.paid_revenue_marketing) AS paid_revenue_marketing
  , MAX(subq_11.paid_revenue_sales) AS paid_revenue_sales
FROM (
  -- Read From CTE For node_id=rss_10001
  -- Metric Time Dimension 'session_date'
  -- Select: ['__paid_revenue_marketing']
  -- Select: ['__paid_revenue_marketing']
  -- Aggregate Inputs for Simple Metrics
  -- Compute Metrics via Expressions
  SELECT
    SUM(__paid_revenue_marketing) AS paid_revenue_marketing
  FROM rss_10001_cte
) subq_5
CROSS JOIN (
  -- Read From CTE For node_id=rss_10001
  -- Metric Time Dimension 'order_date'
  -- Select: ['__paid_revenue_sales']
  -- Select: ['__paid_revenue_sales']
  -- Aggregate Inputs for Simple Metrics
  -- Compute Metrics via Expressions
  SELECT
    SUM(__paid_revenue_sales) AS paid_revenue_sales
  FROM rss_10001_cte
) subq_11
