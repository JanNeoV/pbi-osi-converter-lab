-- Combine Aggregated Outputs
-- Write to DataTable
WITH rss_10001_cte AS (
  -- Read Elements From Semantic Model 'orders'
  SELECT
    amount_eur AS __paid_revenue_marketing
    , amount_eur AS __paid_revenue_sales
    , DATE_TRUNC('month', session_date) AS session_date__month
    , DATE_TRUNC('month', order_date) AS order_date__month
    , order_status AS order__order_status
    , session_id AS session
  FROM "benchmark"."main"."orders" orders_src_10000
)

, rss_10002_cte AS (
  -- Read Elements From Semantic Model 'sessions'
  SELECT
    sales_channel
    , is_eligible
    , session_id AS session
  FROM "benchmark"."main"."sessions" sessions_src_10000
)

SELECT
  COALESCE(subq_9.metric_time__month, subq_19.metric_time__month) AS metric_time__month
  , COALESCE(subq_9.session__sales_channel, subq_19.session__sales_channel) AS session__sales_channel
  , MAX(subq_9.paid_revenue_marketing) AS paid_revenue_marketing
  , MAX(subq_19.paid_revenue_sales) AS paid_revenue_sales
FROM (
  -- Constrain Output with WHERE
  -- Select: ['__paid_revenue_marketing', 'session__sales_channel', 'metric_time__month']
  -- Aggregate Inputs for Simple Metrics
  -- Compute Metrics via Expressions
  SELECT
    metric_time__month
    , session__sales_channel
    , SUM(paid_revenue_marketing) AS paid_revenue_marketing
  FROM (
    -- Join Standard Outputs
    -- Select: [
    --   '__paid_revenue_marketing',
    --   'session__sales_channel',
    --   'session__is_eligible',
    --   'order__order_status',
    --   'metric_time__month',
    -- ]
    SELECT
      rss_10001_cte.session_date__month AS metric_time__month
      , rss_10001_cte.order__order_status AS order__order_status
      , rss_10002_cte.sales_channel AS session__sales_channel
      , rss_10002_cte.is_eligible AS session__is_eligible
      , rss_10001_cte.__paid_revenue_marketing AS paid_revenue_marketing
    FROM rss_10001_cte
    LEFT OUTER JOIN
      rss_10002_cte
    ON
      rss_10001_cte.session = rss_10002_cte.session
  ) subq_5
  WHERE session__is_eligible = true AND order__order_status = 'paid'
  GROUP BY
    metric_time__month
    , session__sales_channel
) subq_9
FULL OUTER JOIN (
  -- Constrain Output with WHERE
  -- Select: ['__paid_revenue_sales', 'session__sales_channel', 'metric_time__month']
  -- Aggregate Inputs for Simple Metrics
  -- Compute Metrics via Expressions
  SELECT
    metric_time__month
    , session__sales_channel
    , SUM(paid_revenue_sales) AS paid_revenue_sales
  FROM (
    -- Join Standard Outputs
    -- Select: ['__paid_revenue_sales', 'session__sales_channel', 'session__is_eligible', 'order__order_status', 'metric_time__month']
    SELECT
      rss_10001_cte.order_date__month AS metric_time__month
      , rss_10001_cte.order__order_status AS order__order_status
      , rss_10002_cte.sales_channel AS session__sales_channel
      , rss_10002_cte.is_eligible AS session__is_eligible
      , rss_10001_cte.__paid_revenue_sales AS paid_revenue_sales
    FROM rss_10001_cte
    LEFT OUTER JOIN
      rss_10002_cte
    ON
      rss_10001_cte.session = rss_10002_cte.session
  ) subq_15
  WHERE session__is_eligible = true AND order__order_status = 'paid'
  GROUP BY
    metric_time__month
    , session__sales_channel
) subq_19
ON
  (
    subq_9.session__sales_channel = subq_19.session__sales_channel
  ) AND (
    subq_9.metric_time__month = subq_19.metric_time__month
  )
GROUP BY
  COALESCE(subq_9.metric_time__month, subq_19.metric_time__month)
  , COALESCE(subq_9.session__sales_channel, subq_19.session__sales_channel)
