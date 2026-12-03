# Databricks notebook source
# /// script
# [tool.databricks.environment]
# environment_version = "6"
# ///
# MAGIC %md
# MAGIC # Step 4: from the app to the lakehouse and back (~15 min)
# MAGIC
# MAGIC ```
# MAGIC  DataCart app --writes--> Lakebase  ecommerce.orders, ecommerce.reviews, ...
# MAGIC                              |  (1) Lakehouse Sync: every insert/update/delete, streamed to Delta  (you, in the UI)
# MAGIC                              v
# MAGIC                  Delta       <CATALOG>.<CDF_SCHEMA>.lb_<table>_history          one row per change
# MAGIC                              |  (2) SDP pipeline (pipeline/)
# MAGIC                              v
# MAGIC                  Delta       <CATALOG>.<GOLD_SCHEMA>.<table>_current             current state, incremental (AUTO CDC)
# MAGIC                              <CATALOG>.<GOLD_SCHEMA>.product_insights            analytics and stats per product
# MAGIC                              <CATALOG>.<GOLD_SCHEMA>.review_sentiment            ai_analyze_sentiment per review
# MAGIC                              |  (3) synced tables: Delta -> Postgres
# MAGIC                              v
# MAGIC  DataCart app <--reads--- Lakebase  <GOLD_SCHEMA>.product_insights_synced   -> Insights tab, best-seller badges
# MAGIC                                     <GOLD_SCHEMA>.review_sentiment_synced   -> sentiment filter on reviews
# MAGIC ```
# MAGIC
# MAGIC ## (1) Do this first, in the Lakebase UI: turn on Lakehouse Sync
# MAGIC Lakehouse Sync reads the Postgres write-ahead log and writes each table's change history into Unity Catalog as a
# MAGIC Delta table. Nothing to deploy and no compute to manage: it is a feature of your Lakebase branch.
# MAGIC
# MAGIC 1. Run the **first three code cells** below (install, config, checks). The last one prints your exact values and checks the prerequisites
# MAGIC    (Postgres 17, `REPLICA IDENTITY FULL` on the tables, the destination schema exists).
# MAGIC 2. Open **Lakebase** from the app switcher (top right) and open your project.
# MAGIC 3. Open the branch printed below (`production`), then its **Lakehouse sync** tab.
# MAGIC 4. Click **Start sync** and fill in:
# MAGIC    * **Database**: `databricks_postgres`
# MAGIC    * **Postgres schema**: `ecommerce`
# MAGIC    * **Destination catalog**: your `CATALOG`
# MAGIC    * **Destination schema**: your `CDF_SCHEMA` (created for you in step 1)
# MAGIC 5. Start it. The sync takes a snapshot of every table in `ecommerce`, then keeps streaming changes.
# MAGIC 6. Come back and run the rest of the notebook (**Run all** is fine): it waits for the history tables to appear.
# MAGIC
# MAGIC One sync covers the whole Postgres schema, including tables you add later.
# MAGIC
# MAGIC ### On Databricks Free Edition (`FREE_EDITION = True`): skip the UI steps
# MAGIC Free Edition keeps every catalog on default storage, which Lakehouse Sync does not support. So (1) becomes:
# MAGIC
# MAGIC ```
# MAGIC  Lakebase  ecommerce.*  --(1) registered as a Unity Catalog catalog-->  datacart_pg_<user>.ecommerce.*   (live, read-only)
# MAGIC                                                                         |  (2) SDP pipeline: AUTO CDC FROM SNAPSHOT
# MAGIC                                                                         v
# MAGIC                                                       <CATALOG>.<GOLD_SCHEMA>.<table>_current, ... (same as above)
# MAGIC ```
# MAGIC
# MAGIC Just **Run all**: the third code cell registers the catalog for you. Each pipeline update reads the Postgres tables
# MAGIC through it and applies only what changed since the last snapshot. You lose the change-by-change history
# MAGIC (`lb_<table>_history`), but everything from (2) on is the same.

# COMMAND ----------

# MAGIC %pip install -q "psycopg[binary]>=3.2"
# MAGIC %restart_python

# COMMAND ----------

# MAGIC %run ./_workshop_config

# COMMAND ----------

target = lakebase_target(PROJECT_NAME, BRANCH)
problems = []
if not CATALOG:
    problems.append("CATALOG is not set in workshop_variables.")
elif not FREE_EDITION and not spark.catalog.databaseExists(f"{CATALOG}.{CDF_SCHEMA}"):
    problems.append(f"Destination schema {CATALOG}.{CDF_SCHEMA} does not exist: run 01_workshop_setup.")
if not FREE_EDITION and target["pg_version"] and target["pg_version"] < 17:
    problems.append(f"Your project runs Postgres {target['pg_version']}; Lakehouse Sync needs Postgres 17.")
with pg_connect(target) as conn:
    identity = dict(conn.execute(
        "SELECT c.relname, c.relreplident FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE n.nspname = %s AND c.relkind = 'r'", (PG_SCHEMA,)).fetchall())
missing = [t for t in APP_TABLES if t not in identity]
not_full = [t for t, r in identity.items() if r != "f"]
if missing:
    problems.append(f"Tables missing in Lakebase: {missing}. Run 02_seed_lakebase.")
if not_full and not FREE_EDITION:
    problems.append(f"REPLICA IDENTITY is not FULL on {not_full}. Run 02_seed_lakebase (step 2.3) again.")

if FREE_EDITION:
    print("FREE_EDITION = True: no Lakehouse Sync. Your Lakebase database is registered in Unity Catalog instead.\n")
    if not problems:
        ensure_lakebase_catalog(target)
        show_link("Lakebase catalog (Catalog Explorer)", catalog_explorer_url(LAKEBASE_CATALOG, PG_SCHEMA))
    print()
else:
    print("Enter these values in Lakebase > your project > branch > Lakehouse sync > Start sync:\n")
    print(f"  Project              : {target['project_id']}")
    print(f"  Branch               : {target['branch_id']}")
    print(f"  Database             : {PG_DATABASE}")
    print(f"  Postgres schema      : {PG_SCHEMA}")
    print(f"  Destination catalog  : {CATALOG}")
    print(f"  Destination schema   : {CDF_SCHEMA}\n")
print("Prerequisites:", "all good." if not problems else "")
for p in problems:
    print(f"  - {p}")

# COMMAND ----------

# MAGIC %md
# MAGIC ### 4.1 Wait for the change feed
# MAGIC After you click **Start sync**, one Delta table per Postgres table appears in `<CATALOG>.<CDF_SCHEMA>`, named
# MAGIC `lb_<table>_history`. Each row is one change, with the table's columns plus:
# MAGIC
# MAGIC | Column | Meaning |
# MAGIC |---|---|
# MAGIC | `_pg_change_type` | `insert`, `update_preimage` (row before an update), `update_postimage` (row after), `delete` |
# MAGIC | `_pg_lsn` | Postgres log sequence number: the order changes happened in |
# MAGIC | `_pg_xid` | Postgres transaction ID |
# MAGIC | `_timestamp`, `_sort_by` | When the sync processed the change, and a monotonic sort key |
# MAGIC
# MAGIC **Free Edition:** there is no change feed. The cell queries the live Postgres tables through the Lakebase catalog
# MAGIC instead, from Spark, with no copy job.

# COMMAND ----------

CDC_COLUMNS = ["_pg_change_type", "_pg_lsn", "_pg_xid", "_timestamp", "_sort_by"]


def history_table(t):
    return f"`{CATALOG}`.`{CDF_SCHEMA}`.lb_{t}_history"


def wait_for_change_feed(timeout_s=1800, poll_s=20):
    start = time.time()
    while time.time() - start < timeout_s:
        ready = [t for t in APP_TABLES if spark.catalog.tableExists(f"{CATALOG}.{CDF_SCHEMA}.lb_{t}_history")]
        print(f"[{int(time.time() - start)}s] history tables ready: {len(ready)}/{len(APP_TABLES)}"
              + ("" if ready else "  (did you click Start sync in the Lakebase UI?)"))
        if len(ready) == len(APP_TABLES):
            counts = {t: spark.table(history_table(t)).count() for t in APP_TABLES}
            if counts["products"] > 0:
                return counts
        time.sleep(poll_s)
    raise TimeoutError("The change feed is not there yet. Check the Lakehouse sync tab in the Lakebase UI, then re-run this cell.")


def lakebase_table(t):
    return f"`{LAKEBASE_CATALOG}`.`{PG_SCHEMA}`.{t}"


if FREE_EDITION:
    for t in APP_TABLES:
        print(f"{LAKEBASE_CATALOG}.{PG_SCHEMA}.{t}: {spark.table(lakebase_table(t)).count()} rows (live from Postgres)")
    show_link("Lakebase catalog (Catalog Explorer)", catalog_explorer_url(LAKEBASE_CATALOG, PG_SCHEMA))
    display(spark.sql(f"SELECT id, product_id, rating, title, created_at FROM {lakebase_table('reviews')} ORDER BY id DESC LIMIT 10"))
else:
    counts = wait_for_change_feed()
    for t, n in counts.items():
        print(f"{CATALOG}.{CDF_SCHEMA}.lb_{t}_history: {n} changes")
    show_link("Change feed (Catalog Explorer)", catalog_explorer_url(CATALOG, CDF_SCHEMA))
    display(spark.sql(f"SELECT _pg_change_type, _pg_lsn, _timestamp, id, product_id, rating, title FROM {history_table('reviews')} ORDER BY _pg_lsn DESC LIMIT 10"))

# COMMAND ----------

# MAGIC %md
# MAGIC ### 4.2 The pipeline: current state, then two gold tables
# MAGIC The pipeline is plain SQL in the `pipeline/` folder next to this notebook, one dataset per file. Open the files: they are short.
# MAGIC
# MAGIC | File | Dataset | What it does |
# MAGIC |---|---|---|
# MAGIC | `lakehouse_sync/products_current.sql`, `inventory_current.sql`, `orders_current.sql`, `order_items_current.sql`, `reviews_current.sql` | streaming tables `<table>_current` | `AUTO CDC` replays the change feed in LSN order: inserts and updates upsert, deletes remove. One row per key, the same as Postgres right now. **Incremental**: each update reads only the new changes. |
# MAGIC | `product_insights.sql` | materialized view `product_insights` | Analytics and stats per product: units and revenue (all time and last 30 days), sales rank, stock on hand and stock state, average rating. |
# MAGIC | `lakehouse_sync/review_sentiment.sql` | streaming table `review_sentiment` | Runs **`ai_analyze_sentiment`** on each new or edited review as it streams in, so each review is analyzed once. |
# MAGIC
# MAGIC **Free Edition** uses `pipeline/free_edition/` instead of `pipeline/lakehouse_sync/`:
# MAGIC
# MAGIC | File | Dataset | What it does |
# MAGIC |---|---|---|
# MAGIC | `free_edition/current_tables.py` | streaming tables `<table>_current` | `AUTO CDC FROM SNAPSHOT` reads each Postgres table through the Lakebase catalog, compares it with the last snapshot and applies only the differences. Same tables as above. |
# MAGIC | `free_edition/review_sentiment.sql` | materialized view `review_sentiment` | `ai_analyze_sentiment` over `reviews_current`, recomputed on each update (~250 reviews). |
# MAGIC
# MAGIC The pipeline gets two parameters, `source_catalog` and `source_schema`, which point it at your change feed
# MAGIC (on Free Edition, at the Lakebase catalog and the `ecommerce` schema).
# MAGIC It runs on **serverless** compute, triggered (not continuous): each update processes what is new, then stops.

# COMMAND ----------


def pipeline_spec():
    files = [f"{PIPELINE_SOURCE_PATH}/{f}" for f in sorted(os.listdir(PIPELINE_SOURCE_PATH)) if f.endswith(".sql")]
    files += [f"{PIPELINE_MODE_PATH}/{f}" for f in sorted(os.listdir(PIPELINE_MODE_PATH)) if f.endswith((".sql", ".py"))]
    source = {"source_catalog": LAKEBASE_CATALOG, "source_schema": PG_SCHEMA} if FREE_EDITION else \
             {"source_catalog": CATALOG, "source_schema": CDF_SCHEMA}
    return {
        "name": PIPELINE_NAME,
        "catalog": CATALOG,
        "schema": GOLD_SCHEMA,
        "serverless": True,
        "continuous": False,
        "development": False,
        "channel": "CURRENT",
        "root_path": PIPELINE_SOURCE_PATH,
        "libraries": [{"file": {"path": f}} for f in files],
        "configuration": source,
    }


def find_pipeline():
    found = api("GET", "/api/2.0/pipelines", query={"filter": f"name LIKE '{PIPELINE_NAME}'"}).get("statuses") or []
    return found[0]["pipeline_id"] if found else None


def run_pipeline(pipeline_id, timeout_s=2400, poll_s=20):
    update_id = retry_until_ready(lambda: api("POST", f"/api/2.0/pipelines/{pipeline_id}/updates", body={}),
                                  what="pipeline")["update_id"]
    start = time.time()
    while time.time() - start < timeout_s:
        update = api("GET", f"/api/2.0/pipelines/{pipeline_id}/updates/{update_id}").get("update") or {}
        state = update.get("state")
        print(f"[{int(time.time() - start)}s] pipeline update {state}")
        if state == "COMPLETED":
            return update_id
        if state in ("FAILED", "CANCELED"):
            events = api("GET", f"/api/2.0/pipelines/{pipeline_id}/events",
                         query={"filter": "level='ERROR'", "max_results": 5}).get("events") or []
            for e in events:
                print("ERROR:", e.get("message"), ((e.get("error") or {}).get("exceptions") or [{}])[0].get("message", "")[:500])
            raise RuntimeError(f"Pipeline update {state}. Open the pipeline page to see the details.")
        time.sleep(poll_s)
    raise TimeoutError("The pipeline update is still running. Re-run this cell to keep waiting.")


pipeline_id = find_pipeline()
if pipeline_id:
    api("PUT", f"/api/2.0/pipelines/{pipeline_id}", body={**pipeline_spec(), "id": pipeline_id})
    print(f"Updated pipeline {PIPELINE_NAME} ({pipeline_id})")
else:
    pipeline_id = api("POST", "/api/2.0/pipelines", body=pipeline_spec())["pipeline_id"]
    print(f"Created pipeline {PIPELINE_NAME} ({pipeline_id})")
show_link("Pipeline", f"{WORKSPACE_HOST}/pipelines/{pipeline_id}")
run_pipeline(pipeline_id)

# COMMAND ----------

# MAGIC %md
# MAGIC ### 4.3 Look at what it built
# MAGIC `orders_current` matches Postgres row for row, even though it was built from a log of changes (or, on Free Edition,
# MAGIC from snapshots).

# COMMAND ----------

GOLD = f"`{CATALOG}`.`{GOLD_SCHEMA}`"
with pg_connect(target) as conn:
    pg_orders = conn.execute(f"SELECT count(*) FROM {PG_SCHEMA}.orders").fetchone()[0]
print(f"orders in Lakebase: {pg_orders}   orders_current in Delta: {spark.table(f'{GOLD}.orders_current').count()}")
display(spark.sql(f"SELECT product_id, name, units_sold, revenue, units_sold_30d, sales_rank, stock_on_hand, stock_status, avg_rating FROM {GOLD}.product_insights ORDER BY sales_rank"))
display(spark.sql(f"SELECT sentiment, count(*) AS reviews, round(avg(rating), 2) AS avg_rating FROM {GOLD}.review_sentiment GROUP BY 1 ORDER BY 2 DESC"))

# COMMAND ----------

# MAGIC %md
# MAGIC ### 4.4 Sync the gold tables back to Lakebase (reverse ETL)
# MAGIC A **synced table** keeps a read-only Postgres copy of a Unity Catalog table, maintained by a managed pipeline.
# MAGIC Both use **snapshot** mode: the tables are small, so a full copy on each refresh is the simple, cheap option
# MAGIC (triggered and continuous modes stream only the changes, and need Change Data Feed on the source table).
# MAGIC
# MAGIC | Source (Delta) | Synced table (Unity Catalog) | Postgres table the app reads |
# MAGIC |---|---|---|
# MAGIC | `<GOLD_SCHEMA>.product_insights` | `<GOLD_SCHEMA>.product_insights_synced` | `<GOLD_SCHEMA>.product_insights_synced` |
# MAGIC | `<GOLD_SCHEMA>.review_sentiment` | `<GOLD_SCHEMA>.review_sentiment_synced` | `<GOLD_SCHEMA>.review_sentiment_synced` |
# MAGIC
# MAGIC The first sync of each starts a pipeline (a few minutes). The cell waits for both.

# COMMAND ----------

SyncPolicy = postgres.SyncedTableSyncedTableSpecSyncedTableSchedulingPolicy
READY = {"SYNCED_TABLE_ONLINE", "SYNCED_TABLE_ONLINE_NO_PENDING_UPDATE", "SYNCED_TABLE_ONLINE_TRIGGERED_UPDATE",
         "SYNCED_TABLE_ONLINE_CONTINUOUS_UPDATE"}
SYNCS = {f"{CATALOG}.{GOLD_SCHEMA}.{INSIGHTS_TABLE}": "product_id", f"{CATALOG}.{GOLD_SCHEMA}.{SENTIMENT_TABLE}": "review_id"}


def synced_table(source):
    try:
        return w.postgres.get_synced_table(name=f"synced_tables/{source}_synced")
    except NotFound:
        return None


def last_sync_end(status):
    end = status.last_sync.sync_end_time if status and status.last_sync else None
    if end is None:
        return None
    return end.ToDatetime(timezone.utc) if hasattr(end, "ToDatetime") else end


def wait_for_syncs(timeout_s=1800, poll_s=20):
    """Wait until every synced table is online and has finished its first sync."""
    start = time.time()
    while time.time() - start < timeout_s:
        done = 0
        for source in SYNCS:
            status = (synced_table(source) or postgres.SyncedTable()).status
            state = status.detailed_state.value if status and status.detailed_state else "PENDING"
            last = last_sync_end(status)
            if "FAILED" in state:
                raise RuntimeError(f"Sync of {source} failed: {status.message}")
            ok = state in READY and last is not None
            done += ok
            print(f"[{int(time.time() - start)}s] {source.rsplit('.', 1)[-1]}_synced: {state}" + (" (done)" if ok else ""))
        if done == len(SYNCS):
            return
        time.sleep(poll_s)
    raise TimeoutError("The syncs are still running. Re-run this cell in a minute.")


for source, key in SYNCS.items():
    if synced_table(source):
        print(f"Synced table {source}_synced already exists.")
        continue
    print(f"Creating synced table {source}_synced ...")
    w.postgres.create_synced_table(
        synced_table_id=f"{source}_synced",
        synced_table=postgres.SyncedTable(spec=postgres.SyncedTableSyncedTableSpec(
            source_table_full_name=source,
            primary_key_columns=[key],
            scheduling_policy=SyncPolicy.SNAPSHOT,
            branch=target["branch"],
            postgres_database=PG_DATABASE,
            create_database_objects_if_missing=True,
            new_pipeline_spec=postgres.NewPipelineSpec(storage_catalog=CATALOG, storage_schema=GOLD_SCHEMA),
        )),
    ).wait()
wait_for_syncs()
show_link("Synced tables (Catalog Explorer)", catalog_explorer_url(CATALOG, GOLD_SCHEMA))

# COMMAND ----------

# MAGIC %md
# MAGIC ### 4.5 Let the app read them
# MAGIC In Postgres a synced table is a normal (read-only) table, owned by the sync. The app's service principal needs
# MAGIC `USAGE` on the schema and `SELECT` on the tables, like for any other table. The app checks every 30 seconds.

# COMMAND ----------

sp = wait_for_app_sp()


def grant_gold_to_app():
    with pg_connect(target) as conn:
        grant_schema(conn, GOLD_SCHEMA, sp, privileges="SELECT", sequences=False)
        return pg_query(conn, f"""
            SELECT (SELECT count(*) FROM "{GOLD_SCHEMA}".{INSIGHTS_TABLE}_synced) AS insight_rows,
                   (SELECT count(*) FROM "{GOLD_SCHEMA}".{SENTIMENT_TABLE}_synced) AS sentiment_rows""")


display(grant_gold_to_app())
print(f"App service principal {sp} can now read {GOLD_SCHEMA}.{INSIGHTS_TABLE}_synced and {GOLD_SCHEMA}.{SENTIMENT_TABLE}_synced")
show_link("DataCart (open)", (get_app() or {}).get("url"))

# COMMAND ----------

# MAGIC %md
# MAGIC ### 4.6 Hands on: the lakehouse, inside the app
# MAGIC Reload the app (give it up to 30 seconds).
# MAGIC 1. An **Insights** tab appears: KPIs, top products by revenue and a restock list, all computed by the pipeline.
# MAGIC    The app runs no aggregation; it reads ~30 pre-computed rows from Postgres.
# MAGIC 2. Product cards show **#n best seller** badges from the same synced table.
# MAGIC 3. Open a product with mixed reviews (try **USB-C Charger** or **Smart Watch**): each review has an AI **sentiment**
# MAGIC    badge, and you can filter by Positive / Negative / Mixed / Neutral.
# MAGIC
# MAGIC Nothing in the app was redeployed. It found the tables and switched the features on.
# MAGIC
# MAGIC ### 4.7 Close the loop
# MAGIC Write a review in the app (a strongly worded one is more fun), buy something, then run the next cell. It waits for
# MAGIC your review to arrive in the change feed, runs the pipeline (only your new changes are processed, and only your
# MAGIC review goes through the AI function), refreshes both synced tables, and re-grants. Reload the product page: your
# MAGIC review now has a sentiment. (On Free Edition there is nothing to wait for: the pipeline reads Postgres directly.)

# COMMAND ----------



def refresh_syncs(timeout_s=1800, poll_s=20):
    """Start a refresh of every synced table and wait for those exact updates to finish."""
    updates = {}
    for source in SYNCS:
        sync_pipeline = synced_table(source).status.pipeline_id
        updates[source] = (sync_pipeline, w.pipelines.start_update(pipeline_id=sync_pipeline).update_id)
    start = time.time()
    while time.time() - start < timeout_s:
        states = {s: w.pipelines.get_update(pipeline_id=p, update_id=u).update.state.value for s, (p, u) in updates.items()}
        print(f"[{int(time.time() - start)}s] " + ", ".join(f"{s.rsplit('.', 1)[-1]}_synced: {st}" for s, st in states.items()))
        if any(st in ("FAILED", "CANCELED") for st in states.values()):
            raise RuntimeError(f"A sync refresh did not complete: {states}")
        if all(st == "COMPLETED" for st in states.values()):
            return
        time.sleep(poll_s)
    raise TimeoutError("The sync refreshes are still running. Re-run this cell in a minute.")


if not FREE_EDITION:
    with pg_connect(target) as conn:
        latest_review = conn.execute(f"SELECT max(id) FROM {PG_SCHEMA}.reviews").fetchone()[0]
    print(f"Waiting for review {latest_review} to reach the change feed...")
    for _ in range(60):
        if spark.sql(f"SELECT max(id) AS m FROM {history_table('reviews')}").first().m >= latest_review:
            break
        time.sleep(10)
run_pipeline(pipeline_id)
refresh_syncs()
display(grant_gold_to_app())  # re-grant in case the refresh replaced the Postgres tables
display(spark.sql(f"SELECT review_id, product_id, rating, sentiment, analyzed_at FROM {GOLD}.review_sentiment ORDER BY review_id DESC LIMIT 5"))
print("Reload the app.")

# COMMAND ----------

# MAGIC %md
# MAGIC **Done.** When you have finished the workshop, run `99_cleanup`.
