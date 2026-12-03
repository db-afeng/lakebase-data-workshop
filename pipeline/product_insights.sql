-- Gold: analytics and stats per product, synced back to Lakebase for the app's Insights tab.
--
-- Joins the current state of five app tables. A materialized view recomputes whenever its inputs change,
-- so the numbers always match the latest change feed after a pipeline update.

CREATE OR REFRESH MATERIALIZED VIEW product_insights
COMMENT 'DataCart analytics and stats per product: sales, stock state and ratings. Synced to Lakebase as product_insights_synced.'
AS
WITH sales AS (
  SELECT
    oi.product_id,
    SUM(oi.quantity) AS units_sold,
    SUM(oi.line_total) AS revenue,
    COUNT(DISTINCT oi.order_id) AS order_count,
    SUM(CASE WHEN o.created_at >= current_timestamp() - INTERVAL 30 DAYS THEN oi.quantity ELSE 0 END) AS units_sold_30d,
    SUM(CASE WHEN o.created_at >= current_timestamp() - INTERVAL 30 DAYS THEN oi.line_total ELSE 0 END) AS revenue_30d
  FROM order_items_current oi
  JOIN orders_current o ON o.id = oi.order_id
  WHERE o.status <> 'cancelled'
  GROUP BY oi.product_id
),
ratings AS (
  SELECT product_id, AVG(rating) AS avg_rating, COUNT(*) AS review_count
  FROM reviews_current
  GROUP BY product_id
)
SELECT
  p.id AS product_id,
  p.name,
  p.category,
  CAST(p.price AS DOUBLE) AS price,
  CAST(COALESCE(s.units_sold, 0) AS INT) AS units_sold,
  CAST(COALESCE(s.revenue, 0) AS DOUBLE) AS revenue,
  CAST(COALESCE(s.order_count, 0) AS INT) AS order_count,
  CAST(COALESCE(s.units_sold_30d, 0) AS INT) AS units_sold_30d,
  CAST(COALESCE(s.revenue_30d, 0) AS DOUBLE) AS revenue_30d,
  CAST(ROW_NUMBER() OVER (ORDER BY COALESCE(s.units_sold, 0) DESC, p.id) AS INT) AS sales_rank,
  CAST(COALESCE(i.quantity, 0) AS INT) AS stock_on_hand,
  CAST(COALESCE(i.reorder_level, 10) AS INT) AS reorder_level,
  CASE
    WHEN COALESCE(i.quantity, 0) <= 0 THEN 'out_of_stock'
    WHEN i.quantity <= i.reorder_level THEN 'low_stock'
    ELSE 'in_stock'
  END AS stock_status,
  CAST(ROUND(COALESCE(r.avg_rating, 0), 2) AS DOUBLE) AS avg_rating,
  CAST(COALESCE(r.review_count, 0) AS INT) AS review_count,
  current_timestamp() AS refreshed_at
FROM products_current p
LEFT JOIN sales s ON s.product_id = p.id
LEFT JOIN inventory_current i ON i.product_id = p.id
LEFT JOIN ratings r ON r.product_id = p.id;
