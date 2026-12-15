-- Constrain Output with WHERE
-- Select: ['__paid_revenue_marketing', 'metric_time__month']
-- Aggregate Inputs for Simple Metrics
-- Compute Metrics via Expressions
-- Write to DataTable
SELECT
  metric_time__month
  , SUM(paid_revenue_marketing) AS paid_revenue_marketing
FROM (
  -- Join Standard Outputs
  -- Select: ['__paid_revenue_marketing', 'session__is_eligible', 'order__order_status', 'metric_time__month']
  SELECT
    DATE_TRUNC('month', orders_src_10000.session_date) AS metric_time__month
    , orders_src_10000.order_status AS order__order_status
    , sessions_src_10000.is_eligible AS session__is_eligible
    , orders_src_10000.amount_eur AS paid_revenue_marketing
  FROM "benchmark"."main"."orders" orders_src_10000
  LEFT OUTER JOIN
    "benchmark"."main"."sessions" sessions_src_10000
  ON
    orders_src_10000.session_id = sessions_src_10000.session_id
) subq_5
WHERE session__is_eligible = true AND order__order_status = 'paid'
GROUP BY
  metric_time__month
