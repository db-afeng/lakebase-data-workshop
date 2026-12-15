-- Live return on ad spend: attributed revenue in the last 60 minutes (Lakebase) over an hour of each campaign's
-- daily budget (ad-platform extract in the lakehouse).
SELECT m.campaign_id, m.campaign_name, m.channel, m.always_on, m.target_roas,
       coalesce(r.orders, 0)                       AS orders,
       coalesce(r.revenue, 0)                      AS revenue,
       m.daily_budget / 24                         AS spend_last_hour,
       coalesce(r.revenue, 0) / (m.daily_budget / 24) AS roas,
       coalesce(r.orders_5m, 0)                    AS orders_5m
FROM {{lh}}.marketing_campaigns m
LEFT JOIN (SELECT campaign_id, count(*) AS orders, sum(total) AS revenue,
                  count_if(created_at >= current_timestamp() - INTERVAL 5 MINUTES) AS orders_5m
             FROM {{live}}.orders
            WHERE created_at >= current_timestamp() - INTERVAL 60 MINUTES AND campaign_id IS NOT NULL
            GROUP BY campaign_id) r ON r.campaign_id = m.campaign_id
ORDER BY roas DESC
