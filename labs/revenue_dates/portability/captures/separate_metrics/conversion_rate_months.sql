-- Compute Metrics via Expressions
-- Write to DataTable
SELECT
  metric_time__month
  , CAST(converted_sessions AS DOUBLE) / CAST(NULLIF(eligible_sessions, 0) AS DOUBLE) AS conversion_rate
FROM (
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
) subq_5
