-- Combine Aggregated Outputs
-- Write to DataTable
SELECT
  MAX(subq_5.paid_revenue_marketing) AS paid_revenue_marketing
  , MAX(subq_12.conversion_rate) AS conversion_rate
FROM (
  -- Read Elements From Semantic Model 'orders'
  -- Metric Time Dimension 'session_date'
  -- Select: ['__paid_revenue_marketing']
  -- Select: ['__paid_revenue_marketing']
  -- Aggregate Inputs for Simple Metrics
  -- Compute Metrics via Expressions
  SELECT
    SUM(amount_eur) AS paid_revenue_marketing
  FROM "benchmark"."main"."orders" orders_src_10000
) subq_5
CROSS JOIN (
  -- Read Elements From Semantic Model 'sessions'
  -- Metric Time Dimension 'session_date'
  -- Select: ['__converted_sessions', '__eligible_sessions']
  -- Select: ['__converted_sessions', '__eligible_sessions']
  -- Aggregate Inputs for Simple Metrics
  -- Compute Metrics via Expressions
  -- Compute Metrics via Expressions
  SELECT
    CAST(SUM(did_convert) AS DOUBLE) / CAST(NULLIF(COUNT(DISTINCT session_id), 0) AS DOUBLE) AS conversion_rate
  FROM "benchmark"."main"."session_outcomes" sessions_src_10000
) subq_12
