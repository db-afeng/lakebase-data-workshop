-- Gold: AI sentiment for every review, synced back to Lakebase so shoppers can filter reviews by sentiment.
-- Unity Catalog version (USE_CDF_PIPELINES = False): there is no change feed to stream from, so this is a materialized view
-- over reviews_current. ai_analyze_sentiment returns positive, negative, neutral or mixed. A materialized view that
-- calls an AI function is recomputed in full on each pipeline update: about 250 reviews here, so a few seconds.
-- The Lakehouse Sync version (pipeline/lakehouse_sync/review_sentiment.sql) streams instead, and analyzes each review once.

CREATE OR REFRESH MATERIALIZED VIEW review_sentiment
COMMENT 'AI sentiment (ai_analyze_sentiment) per DataCart review. Synced to Lakebase as review_sentiment_synced.'
AS
SELECT
  id AS review_id,
  product_id,
  rating,
  ai_analyze_sentiment(concat_ws('. ', title, body)) AS sentiment,
  current_timestamp() AS analyzed_at
FROM reviews_current;
