-- Orders placed by real people through the storefront app in the last 30 minutes. The traffic notebook only uses
-- simulated customers with ids {{sim_min}}..{{sim_max}}; everyone else (the workshop's seed customers and every
-- signed-in shopper) is a real storefront customer, so this needs no extra flag column.
SELECT o.id,
       unix_millis(o.created_at) AS created_ms,
       o.total, o.status, o.campaign_id,
       c.name  AS customer,
       c.email AS email
FROM {{live}}.orders o
JOIN {{live}}.customers c ON c.id = o.customer_id
WHERE o.created_at >= current_timestamp() - INTERVAL 30 MINUTES
  AND (o.customer_id < {{sim_min}} OR o.customer_id > {{sim_max}})
  AND (c.id < {{sim_min}} OR c.id > {{sim_max}})
ORDER BY o.created_at DESC
LIMIT 8
