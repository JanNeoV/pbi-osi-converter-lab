-- Combine Aggregated Outputs
-- Write to DataTable
WITH sma_10002_cte AS (
  -- Read Elements From Semantic Model 'sessions'
  -- Metric Time Dimension 'session_date'
  SELECT
    DATE_TRUNC('month', session_date) AS metric_time__month
    , session_id AS session
    , sales_channel
    , sales_channel AS session__sales_channel
    , session_id AS __eligible_sessions
    , did_convert AS __converted_sessions
  FROM "benchmark"."main"."session_outcomes" sessions_src_10000
)

SELECT
  COALESCE(subq_9.metric_time__month, subq_14.metric_time__month) AS metric_time__month
  , COALESCE(subq_9.session__sales_channel, subq_14.session__sales_channel) AS session__sales_channel
  , MAX(subq_9.paid_revenue_marketing) AS paid_revenue_marketing
  , MAX(CAST(subq_14.converted_sessions AS DOUBLE) / CAST(NULLIF(subq_14.eligible_sessions, 0) AS DOUBLE)) AS conversion_rate
FROM (
  -- Join Standard Outputs
  -- Select: ['__paid_revenue_marketing', 'session__sales_channel', 'metric_time__month']
  -- Select: ['__paid_revenue_marketing', 'session__sales_channel', 'metric_time__month']
  -- Aggregate Inputs for Simple Metrics
  -- Compute Metrics via Expressions
  SELECT
    DATE_TRUNC('month', orders_src_10000.session_date) AS metric_time__month
    , sma_10002_cte.sales_channel AS session__sales_channel
    , SUM(orders_src_10000.amount_eur) AS paid_revenue_marketing
  FROM "benchmark"."main"."orders" orders_src_10000
  LEFT OUTER JOIN
    sma_10002_cte
  ON
    orders_src_10000.session_id = sma_10002_cte.session
  GROUP BY
    DATE_TRUNC('month', orders_src_10000.session_date)
    , sma_10002_cte.sales_channel
) subq_9
FULL OUTER JOIN (
  -- Read From CTE For node_id=sma_10002
  -- Select: ['__converted_sessions', '__eligible_sessions', 'session__sales_channel', 'metric_time__month']
  -- Select: ['__converted_sessions', '__eligible_sessions', 'session__sales_channel', 'metric_time__month']
  -- Aggregate Inputs for Simple Metrics
  -- Compute Metrics via Expressions
  SELECT
    metric_time__month
    , session__sales_channel
    , SUM(__converted_sessions) AS converted_sessions
    , COUNT(DISTINCT __eligible_sessions) AS eligible_sessions
  FROM sma_10002_cte
  GROUP BY
    metric_time__month
    , session__sales_channel
) subq_14
ON
  (
    subq_9.session__sales_channel = subq_14.session__sales_channel
  ) AND (
    subq_9.metric_time__month = subq_14.metric_time__month
  )
GROUP BY
  COALESCE(subq_9.metric_time__month, subq_14.metric_time__month)
  , COALESCE(subq_9.session__sales_channel, subq_14.session__sales_channel)
