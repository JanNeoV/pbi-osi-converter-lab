-- Combine Aggregated Outputs
-- Write to DataTable
WITH rss_10001_cte AS (
  -- Read Elements From Semantic Model 'orders'
  SELECT
    amount_eur AS __paid_revenue_marketing
    , amount_eur AS __paid_revenue_sales
    , order_status AS order__order_status
    , session_id AS session
  FROM "benchmark"."main"."orders" orders_src_10000
)

, rss_10002_cte AS (
  -- Read Elements From Semantic Model 'sessions'
  SELECT
    is_eligible
    , session_id AS session
  FROM "benchmark"."main"."sessions" sessions_src_10000
)

SELECT
  MAX(subq_9.paid_revenue_marketing) AS paid_revenue_marketing
  , MAX(subq_19.paid_revenue_sales) AS paid_revenue_sales
FROM (
  -- Constrain Output with WHERE
  -- Select: ['__paid_revenue_marketing']
  -- Aggregate Inputs for Simple Metrics
  -- Compute Metrics via Expressions
  SELECT
    SUM(paid_revenue_marketing) AS paid_revenue_marketing
  FROM (
    -- Join Standard Outputs
    -- Select: ['__paid_revenue_marketing', 'session__is_eligible', 'order__order_status']
    SELECT
      rss_10001_cte.order__order_status AS order__order_status
      , rss_10002_cte.is_eligible AS session__is_eligible
      , rss_10001_cte.__paid_revenue_marketing AS paid_revenue_marketing
    FROM rss_10001_cte
    LEFT OUTER JOIN
      rss_10002_cte
    ON
      rss_10001_cte.session = rss_10002_cte.session
  ) subq_5
  WHERE session__is_eligible = true AND order__order_status = 'paid'
) subq_9
CROSS JOIN (
  -- Constrain Output with WHERE
  -- Select: ['__paid_revenue_sales']
  -- Aggregate Inputs for Simple Metrics
  -- Compute Metrics via Expressions
  SELECT
    SUM(paid_revenue_sales) AS paid_revenue_sales
  FROM (
    -- Join Standard Outputs
    -- Select: ['__paid_revenue_sales', 'session__is_eligible', 'order__order_status']
    SELECT
      rss_10001_cte.order__order_status AS order__order_status
      , rss_10002_cte.is_eligible AS session__is_eligible
      , rss_10001_cte.__paid_revenue_sales AS paid_revenue_sales
    FROM rss_10001_cte
    LEFT OUTER JOIN
      rss_10002_cte
    ON
      rss_10001_cte.session = rss_10002_cte.session
  ) subq_15
  WHERE session__is_eligible = true AND order__order_status = 'paid'
) subq_19
