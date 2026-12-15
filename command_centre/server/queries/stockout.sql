-- Stockout risk: live stock, 5-minute sales velocity and open purchase orders (Lakebase) against the supplier lead
-- time in the ERP item master (lakehouse).
WITH v AS (
  SELECT product_id, sum(quantity) / 5.0 AS units_per_min
  FROM {{live}}.order_items
  WHERE created_at >= current_timestamp() - INTERVAL 5 MINUTES
  GROUP BY product_id
), po AS (
  SELECT product_id, min(eta) AS eta, sum(quantity) AS qty
  FROM {{live}}.purchase_orders
  WHERE status = 'open'
  GROUP BY product_id
)
SELECT i.product_id                                  AS id,
       e.sku, e.product_name                         AS name, e.category,
       i.quantity                                    AS stock,
       i.reorder_level,
       coalesce(v.units_per_min, 0)                  AS units_per_min,
       i.quantity / nullif(v.units_per_min, 0)       AS minutes_to_stockout,
       e.lead_time_minutes, e.supplier,
       unix_millis(po.eta)                           AS po_eta_ms,
       po.qty                                        AS po_qty
FROM {{live}}.inventory i
JOIN {{lh}}.erp_product_costs e ON e.item_number = i.product_id
LEFT JOIN v ON v.product_id = i.product_id
LEFT JOIN po ON po.product_id = i.product_id
ORDER BY minutes_to_stockout ASC NULLS LAST, i.product_id
