-- Combine Aggregated Outputs
-- Write to DataTable
WITH rss_10001_cte AS (
  -- Read Elements From Semantic Model 'orders'
  SELECT
    amount_eur AS __paid_revenue_marketing
    , amount_eur AS __paid_revenue_sales
    , DATE_TRUNC('month', session_date) AS session_date__month
    , DATE_TRUNC('month', order_date) AS order_date__month
    , session_id AS session
  FROM "benchmark"."main"."orders" orders_src_10000
)

, rss_10002_cte AS (
  -- Read Elements From Semantic Model 'sessions'
  SELECT
    sales_channel
    , session_id AS session
  FROM "benchmark"."main"."sessions" sessions_src_10000
)

SELECT
  COALESCE(subq_8.metric_time__month, subq_17.metric_time__month) AS metric_time__month
  , COALESCE(subq_8.session__sales_channel, subq_17.session__sales_channel) AS session__sales_channel
  , MAX(subq_8.paid_revenue_marketing) AS paid_revenue_marketing
  , MAX(subq_17.paid_revenue_sales) AS paid_revenue_sales
FROM (
  -- Join Standard Outputs
  -- Select: ['__paid_revenue_marketing', 'session__sales_channel', 'metric_time__month']
  -- Select: ['__paid_revenue_marketing', 'session__sales_channel', 'metric_time__month']
  -- Aggregate Inputs for Simple Metrics
  -- Compute Metrics via Expressions
  SELECT
    rss_10001_cte.session_date__month AS metric_time__month
    , rss_10002_cte.sales_channel AS session__sales_channel
    , SUM(rss_10001_cte.__paid_revenue_marketing) AS paid_revenue_marketing
  FROM rss_10001_cte
  LEFT OUTER JOIN
    rss_10002_cte
  ON
    rss_10001_cte.session = rss_10002_cte.session
  GROUP BY
    rss_10001_cte.session_date__month
    , rss_10002_cte.sales_channel
) subq_8
FULL OUTER JOIN (
  -- Join Standard Outputs
  -- Select: ['__paid_revenue_sales', 'session__sales_channel', 'metric_time__month']
  -- Select: ['__paid_revenue_sales', 'session__sales_channel', 'metric_time__month']
  -- Aggregate Inputs for Simple Metrics
  -- Compute Metrics via Expressions
  SELECT
    rss_10001_cte.order_date__month AS metric_time__month
    , rss_10002_cte.sales_channel AS session__sales_channel
    , SUM(rss_10001_cte.__paid_revenue_sales) AS paid_revenue_sales
  FROM rss_10001_cte
  LEFT OUTER JOIN
    rss_10002_cte
  ON
    rss_10001_cte.session = rss_10002_cte.session
  GROUP BY
    rss_10001_cte.order_date__month
    , rss_10002_cte.sales_channel
) subq_17
ON
  (
    subq_8.session__sales_channel = subq_17.session__sales_channel
  ) AND (
    subq_8.metric_time__month = subq_17.metric_time__month
  )
GROUP BY
  COALESCE(subq_8.metric_time__month, subq_17.metric_time__month)
  , COALESCE(subq_8.session__sales_channel, subq_17.session__sales_channel)
