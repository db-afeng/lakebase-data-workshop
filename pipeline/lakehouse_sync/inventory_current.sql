-- Current state of ecommerce.inventory (stock levels) in Lakebase, rebuilt incrementally from the change feed.
--
-- Lakehouse Sync writes every insert, update and delete on the Postgres table into the Delta table
-- lb_inventory_history, one row per change, with the change type and the Postgres log sequence number (LSN).
-- AUTO CDC replays those changes in LSN order into a streaming table that holds one row per key:
-- inserts and updates upsert the row, deletes remove it. Each pipeline update only reads the changes
-- that arrived since the last one.

CREATE TEMPORARY VIEW inventory_changes AS
SELECT *
FROM STREAM(`${source_catalog}`.`${source_schema}`.lb_inventory_history)
-- update_preimage is the old version of an updated row; the new version (update_postimage) is all we need.
WHERE _pg_change_type IN ('insert', 'update_postimage', 'delete');

CREATE OR REFRESH STREAMING TABLE inventory_current
COMMENT 'Current state of ecommerce.inventory in Lakebase, rebuilt incrementally from the Lakehouse Sync change feed';

CREATE FLOW inventory_current_cdc AS AUTO CDC INTO inventory_current
FROM STREAM(inventory_changes)
KEYS (product_id)
APPLY AS DELETE WHEN _pg_change_type = 'delete'
SEQUENCE BY STRUCT(_pg_lsn, _sort_by)
COLUMNS * EXCEPT (_pg_change_type, _pg_lsn, _pg_xid, _timestamp, _sort_by)
STORED AS SCD TYPE 1;
