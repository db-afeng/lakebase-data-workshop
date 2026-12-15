-- Daily revenue, last 30 days: 29 archived days from the lakehouse plus today live from Lakebase in one query,
-- with the same 30 days last year for comparison.
SELECT 'history' AS series, CAST(sale_date AS STRING) AS day, sum(revenue) AS revenue, sum(orders) AS orders
FROM {{lh}}.sales_history_minute
WHERE sale_date BETWEEN date_sub({{local_date}}, 29) AND date_sub({{local_date}}, 1)
GROUP BY sale_date
UNION ALL
SELECT 'today' AS series, CAST({{local_date}} AS STRING) AS day, sum(total) AS revenue, count(*) AS orders
FROM {{live}}.orders
WHERE created_at >= {{today_start}}
UNION ALL
SELECT 'last_year' AS series, CAST(date_add(sale_date, 364) AS STRING) AS day, sum(revenue) AS revenue,
       sum(orders) AS orders
FROM {{lh}}.sales_history_minute
WHERE sale_date BETWEEN date_sub({{local_date}}, 393) AND date_sub({{local_date}}, 364)
GROUP BY sale_date
ORDER BY series, day
