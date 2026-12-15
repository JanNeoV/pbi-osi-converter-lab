-- Independent expectation using the raw CSV tables. Dates use ISO 8601.
WITH paid AS (
    SELECT s.session_date, o.order_date, s.sales_channel, o.amount_eur
    FROM raw_orders AS o JOIN raw_sessions AS s ON o.session_id = s.session_id
    WHERE s.is_eligible = true
      AND s.session_date >= '2026-01-01' AND s.session_date < '2026-03-01'
      AND o.order_status = 'paid' AND o.order_date < '2026-03-01'
), allocations AS (
    SELECT substr(CAST(session_date AS VARCHAR),1,7) AS month, sales_channel,
           amount_eur AS marketing, 0 AS sales FROM paid
    UNION ALL
    SELECT substr(CAST(order_date AS VARCHAR),1,7), sales_channel,
           0, amount_eur FROM paid
)
SELECT month, sales_channel, SUM(marketing) AS marketing, SUM(sales) AS sales
FROM allocations GROUP BY month, sales_channel ORDER BY month, sales_channel
