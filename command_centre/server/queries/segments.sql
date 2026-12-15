-- Who is buying right now: last 60 minutes of live orders by CRM loyalty tier and region.
SELECT coalesce(c.loyalty_tier, 'Not in CRM') AS tier,
       coalesce(c.region, 'Unknown')          AS region,
       count(*)                               AS orders,
       sum(o.total)                           AS revenue,
       count(DISTINCT o.customer_id)          AS customers
FROM {{live}}.orders o
LEFT JOIN {{lh}}.crm_customers c ON c.customer_id = o.customer_id
WHERE o.created_at >= current_timestamp() - INTERVAL 60 MINUTES
GROUP BY 1, 2
