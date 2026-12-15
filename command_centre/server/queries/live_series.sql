-- Revenue and orders per 10-second bucket over the last 15 minutes (live, Lakebase), with last year's run rate for the
-- same minutes (lakehouse history, spread evenly across each minute's six buckets).
SELECT 'live' AS series,
       CAST(floor(unix_timestamp(created_at) / 10) * 10 AS BIGINT) * 1000 AS bucket_ms,
       sum(total) AS revenue,
       count(*)   AS orders
FROM {{live}}.orders
WHERE created_at >= current_timestamp() - INTERVAL 15 MINUTES
GROUP BY 1, 2
UNION ALL
SELECT 'last_year' AS series,
       ((CAST(unix_date(sale_date) + 364 AS BIGINT) * 1440 + minute_of_day) * 60 - {{tz_offset_s}}) * 1000 AS bucket_ms,
       sum(revenue) / 6 AS revenue,
       sum(orders) / 6  AS orders
FROM {{lh}}.sales_history_minute
WHERE sale_date BETWEEN date_sub({{local_date}}, 365) AND date_sub({{local_date}}, 364)
  AND (CAST(unix_date(sale_date) + 364 AS BIGINT) * 1440 + minute_of_day) * 60 - {{tz_offset_s}}
      BETWEEN unix_timestamp(current_timestamp()) - 17 * 60 AND unix_timestamp(current_timestamp()) + 60
GROUP BY 1, 2
ORDER BY series, bucket_ms
