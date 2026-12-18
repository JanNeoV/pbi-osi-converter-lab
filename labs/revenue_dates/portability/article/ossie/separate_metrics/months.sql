-- Combine Aggregated Outputs
-- Write to DataTable
SELECT
  COALESCE(subq_5.metric_time__month, subq_11.metric_time__month) AS metric_time__month
  , MAX(subq_5.paid_revenue_marketing) AS paid_revenue_marketing
  , MAX(CAST(subq_11.converted_sessions AS DOUBLE) / CAST(NULLIF(subq_11.eligible_sessions, 0) AS DOUBLE)) AS conversion_rate
FROM (
  -- Read Elements From Semantic Model 'orders'
  -- Metric Time Dimension 'session_date'
  -- Select: ['__paid_revenue_marketing', 'metric_time__month']
  -- Select: ['__paid_revenue_marketing', 'metric_time__month']
  -- Aggregate Inputs for Simple Metrics
  -- Compute Metrics via Expressions
  SELECT
    DATE_TRUNC('month', session_date) AS metric_time__month
    , SUM(amount_eur) AS paid_revenue_marketing
  FROM "benchmark"."main"."orders" orders_src_10000
  GROUP BY
    DATE_TRUNC('month', session_date)
) subq_5
FULL OUTER JOIN (
  -- Read Elements From Semantic Model 'sessions'
  -- Metric Time Dimension 'session_date'
  -- Select: ['__converted_sessions', '__eligible_sessions', 'metric_time__month']
  -- Select: ['__converted_sessions', '__eligible_sessions', 'metric_time__month']
  -- Aggregate Inputs for Simple Metrics
  -- Compute Metrics via Expressions
  SELECT
    DATE_TRUNC('month', session_date) AS metric_time__month
    , SUM(did_convert) AS converted_sessions
    , COUNT(DISTINCT session_id) AS eligible_sessions
  FROM "benchmark"."main"."session_outcomes" sessions_src_10000
  GROUP BY
    DATE_TRUNC('month', session_date)
) subq_11
ON
  subq_5.metric_time__month = subq_11.metric_time__month
GROUP BY
  COALESCE(subq_5.metric_time__month, subq_11.metric_time__month)
