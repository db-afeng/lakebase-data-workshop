-- Revenue, gross margin (ERP standard cost) and growth vs last year by category, last 60 minutes.
WITH live AS (
  SELECT e.category,
         sum(i.line_total)              AS revenue,
         sum(i.quantity)                AS units,
         sum(i.quantity * e.unit_cost)  AS cost
  FROM {{live}}.order_items i
  JOIN {{lh}}.erp_product_costs e ON e.item_number = i.product_id
  WHERE i.created_at >= current_timestamp() - INTERVAL 60 MINUTES
  GROUP BY e.category
), now_min AS (
  SELECT CAST(floor((unix_timestamp(current_timestamp()) + {{tz_offset_s}}) / 60) AS BIGINT) AS m
), ly AS (
  SELECT h.category, sum(h.revenue) AS ly_revenue
  FROM {{lh}}.sales_history_minute h CROSS JOIN now_min n
  WHERE h.sale_date BETWEEN date_sub({{local_date}}, 365) AND date_sub({{local_date}}, 364)
    AND (unix_date(h.sale_date) + 364) * 1440 + h.minute_of_day BETWEEN n.m - 60 AND n.m - 1
  GROUP BY h.category
)
SELECT live.category, live.revenue, live.units, live.cost,
       (live.revenue - live.cost) / nullif(live.revenue, 0) AS margin_pct,
       ly.ly_revenue
FROM live LEFT JOIN ly ON ly.category = live.category
ORDER BY live.revenue DESC
