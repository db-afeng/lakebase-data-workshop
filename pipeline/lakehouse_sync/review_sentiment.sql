-- Gold: AI sentiment for every review, synced back to Lakebase so shoppers can filter reviews by sentiment.
--
-- ai_analyze_sentiment is a built-in Databricks AI function: it returns positive, negative, neutral or mixed.
-- It runs inside the stream, on the change feed, so each pipeline update only analyzes reviews that are new
-- or edited since the last update. The 250 seed reviews are analyzed once, not on every run.

CREATE TEMPORARY VIEW review_sentiment_changes AS
SELECT
  id AS review_id,
  product_id,
  rating,
  CASE WHEN _pg_change_type <> 'delete' THEN ai_analyze_sentiment(concat_ws('. ', title, body)) END AS sentiment,
  current_timestamp() AS analyzed_at,
  _pg_change_type,
  _pg_lsn,
  _sort_by
FROM STREAM(`${source_catalog}`.`${source_schema}`.lb_reviews_history)
WHERE _pg_change_type IN ('insert', 'update_postimage', 'delete');

CREATE OR REFRESH STREAMING TABLE review_sentiment
COMMENT 'AI sentiment (ai_analyze_sentiment) per DataCart review. Synced to Lakebase as review_sentiment_synced.';

CREATE FLOW review_sentiment_cdc AS AUTO CDC INTO review_sentiment
FROM STREAM(review_sentiment_changes)
KEYS (review_id)
APPLY AS DELETE WHEN _pg_change_type = 'delete'
SEQUENCE BY STRUCT(_pg_lsn, _sort_by)
COLUMNS * EXCEPT (_pg_change_type, _pg_lsn, _sort_by)
STORED AS SCD TYPE 1;
