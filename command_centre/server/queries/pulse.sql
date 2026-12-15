-- Headline KPIs + order pipeline + freshness: one pass over today's live orders, open carts priced from the ERP item
-- master, and last year's comparable revenue from the lakehouse. Placeholders: {{live}} Lakebase schema in UC,
-- {{lh}} lakehouse schema, {{today_start}} local midnight (UTC instant), {{local_date}}, {{tz_offset_s}}.
WITH o AS (
  SELECT
    count_if(created_at >= {{today_start}})                                           AS orders_today,
    sum(CASE WHEN created_at >= {{today_start}} THEN total END)                       AS revenue_today,
    min(CASE WHEN created_at >= {{today_start}} THEN created_at END)                  AS first_today,
    count_if(created_at >= current_timestamp() - INTERVAL 60 SECONDS)                 AS orders_last_min,
    sum(CASE WHEN created_at >= current_timestamp() - INTERVAL 60 MINUTES THEN total END) AS revenue_last_hour,
    avg(CASE WHEN created_at >= current_timestamp() - INTERVAL 15 MINUTES THEN total END) AS aov_15m,
    count_if(created_at >= current_timestamp() - INTERVAL 10 MINUTES AND status = 'pending')   AS f_pending,
    count_if(created_at >= current_timestamp() - INTERVAL 10 MINUTES AND status = 'confirmed') AS f_confirmed,
    count_if(created_at >= current_timestamp() - INTERVAL 10 MINUTES AND status = 'shipped')   AS f_shipped,
    count_if(created_at >= current_timestamp() - INTERVAL 10 MINUTES AND status = 'delivered') AS f_delivered,
    count_if(created_at >= current_timestamp() - INTERVAL 10 MINUTES AND status = 'cancelled') AS f_cancelled,
    max(created_at)                                                                   AS newest
  FROM {{live}}.orders
  WHERE created_at >= least({{today_start}}, current_timestamp() - INTERVAL 60 MINUTES)
), carts AS (
  SELECT count(DISTINCT c.customer_id) AS open_carts, coalesce(sum(c.quantity * e.list_price), 0) AS open_cart_value
  FROM {{live}}.cart_items c
  JOIN {{lh}}.erp_product_costs e ON e.item_number = c.product_id
), now_min AS (
  -- current local minute since the epoch, the local minute of today's first order, and last year's same minutes
  -- (364 days back keeps the weekday)
  SELECT CAST(floor((unix_timestamp(current_timestamp()) + {{tz_offset_s}}) / 60) AS BIGINT) AS m,
         pmod(CAST(floor((unix_timestamp(o.first_today) + {{tz_offset_s}}) / 60) AS BIGINT), 1440) AS first_m
  FROM o
), ly AS (
  SELECT
    sum(CASE WHEN h.sale_date = date_sub({{local_date}}, 364)
              AND h.minute_of_day >= coalesce(n.first_m, 0)
              AND h.minute_of_day < pmod(n.m, 1440) THEN h.revenue END)          AS ly_revenue_today,
    sum(CASE WHEN (unix_date(h.sale_date) + 364) * 1440 + h.minute_of_day BETWEEN n.m - 60 AND n.m - 1
             THEN h.revenue END)                                                  AS ly_revenue_last_hour
  FROM {{lh}}.sales_history_minute h CROSS JOIN now_min n
  WHERE h.sale_date BETWEEN date_sub({{local_date}}, 365) AND date_sub({{local_date}}, 364)
)
SELECT
  o.orders_today, o.revenue_today, o.orders_last_min, o.revenue_last_hour, o.aov_15m,
  o.f_pending, o.f_confirmed, o.f_shipped, o.f_delivered, o.f_cancelled,
  carts.open_carts, carts.open_cart_value,
  ly.ly_revenue_today, ly.ly_revenue_last_hour,
  unix_millis(o.first_today)         AS first_today_ms,
  unix_millis(o.newest)              AS newest_order_ms,
  unix_millis(current_timestamp())   AS snapshot_ms
FROM o CROSS JOIN carts CROSS JOIN ly
