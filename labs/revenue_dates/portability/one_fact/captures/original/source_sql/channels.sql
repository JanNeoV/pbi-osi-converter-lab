-- Combine Aggregated Outputs
-- Write to DataTable
WITH rss_10001_cte AS (
  -- Read Elements From Semantic Model 'orders'
  SELECT
    amount_eur AS __paid_revenue_marketing
    , amount_eur AS __paid_revenue_sales
    , DATE_TRUNC('month', session_date) AS session_date__month
    , DATE_TRUNC('month', order_date) AS order_date__month
    , sales_channel AS order__sales_channel
  FROM "benchmark"."main"."orders" orders_src_10000
)

SELECT
  COALESCE(subq_5.metric_time__month, subq_11.metric_time__month) AS metric_time__month
  , COALESCE(subq_5.order__sales_channel, subq_11.order__sales_channel) AS order__sales_channel
  , MAX(subq_5.paid_revenue_marketing) AS paid_revenue_marketing
  , MAX(subq_11.paid_revenue_sales) AS paid_revenue_sales
FROM (
  -- Read From CTE For node_id=rss_10001
  -- Metric Time Dimension 'session_date'
  -- Select: ['__paid_revenue_marketing', 'order__sales_channel', 'metric_time__month']
  -- Select: ['__paid_revenue_marketing', 'order__sales_channel', 'metric_time__month']
  -- Aggregate Inputs for Simple Metrics
  -- Compute Metrics via Expressions
  SELECT
    session_date__month AS metric_time__month
    , order__sales_channel
    , SUM(__paid_revenue_marketing) AS paid_revenue_marketing
  FROM rss_10001_cte
  GROUP BY
    session_date__month
    , order__sales_channel
) subq_5
FULL OUTER JOIN (
  -- Read From CTE For node_id=rss_10001
  -- Metric Time Dimension 'order_date'
  -- Select: ['__paid_revenue_sales', 'order__sales_channel', 'metric_time__month']
  -- Select: ['__paid_revenue_sales', 'order__sales_channel', 'metric_time__month']
  -- Aggregate Inputs for Simple Metrics
  -- Compute Metrics via Expressions
  SELECT
    order_date__month AS metric_time__month
    , order__sales_channel
    , SUM(__paid_revenue_sales) AS paid_revenue_sales
  FROM rss_10001_cte
  GROUP BY
    order_date__month
    , order__sales_channel
) subq_11
ON
  (
    subq_5.order__sales_channel = subq_11.order__sales_channel
  ) AND (
    subq_5.metric_time__month = subq_11.metric_time__month
  )
GROUP BY
  COALESCE(subq_5.metric_time__month, subq_11.metric_time__month)
  , COALESCE(subq_5.order__sales_channel, subq_11.order__sales_channel)
