-- The newest orders, enriched with CRM tier and name (lakehouse) and campaign name (ad platform extract).
SELECT o.id,
       unix_millis(o.created_at)                         AS created_ms,
       o.total, o.status, o.channel,
       coalesce(m.campaign_name, 'Organic / direct')     AS campaign,
       coalesce(crm.full_name, 'New shopper')            AS customer,
       coalesce(crm.loyalty_tier, 'Not in CRM')          AS tier,
       coalesce(crm.region, '-')                         AS region
FROM (SELECT id, customer_id, total, status, channel, campaign_id, created_at
        FROM {{live}}.orders
       WHERE created_at >= current_timestamp() - INTERVAL 2 MINUTES
       ORDER BY created_at DESC, id DESC
       LIMIT 14) o
LEFT JOIN {{lh}}.crm_customers crm ON crm.customer_id = o.customer_id
LEFT JOIN {{lh}}.marketing_campaigns m ON m.campaign_id = o.campaign_id
ORDER BY created_ms DESC, o.id DESC
