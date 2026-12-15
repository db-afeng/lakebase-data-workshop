# Databricks notebook source
# /// script
# [tool.databricks.environment]
# environment_version = "6"
# ///
# MAGIC %md
# MAGIC # Step 4: from Lakebase to the lakehouse and back (~15 min)
# MAGIC
# MAGIC The app's tables live in Postgres. This step gets them into the lakehouse, computes two gold tables with an SDP
# MAGIC pipeline, and syncs those back to Postgres, where the app picks them up by itself. There are two ways to do the
# MAGIC first part, and `USE_CDF_PIPELINES` in `workshop_variables` picks one:
# MAGIC
# MAGIC | `USE_CDF_PIPELINES` | (1) Lakebase → lakehouse | (2) The pipeline builds `<table>_current` with |
# MAGIC |---|---|---|
# MAGIC | `False` (default) | Register the Lakebase database as a **Unity Catalog catalog** (`datacart_pg_<user>`): a live, read-only view of Postgres, no copy | `AUTO CDC FROM SNAPSHOT`: each update reads the tables through the catalog and applies what changed |
# MAGIC | `True` | **Lakehouse Sync** streams every insert, update and delete to Delta (`lb_<table>_history`), which you start in the Lakebase UI | `AUTO CDC` replaying the change feed in commit order |
# MAGIC
# MAGIC ![Step 4: the DataCart app writes to Lakebase ecommerce tables; (1) the lakehouse reads them through the Unity Catalog catalog datacart_pg_user by default, or a Lakehouse Sync change feed with USE_CDF_PIPELINES = True; (2) the SDP pipeline builds the current-state tables, product_insights and review_sentiment; (3) synced tables copy the two gold tables back into Lakebase, where the app reads them](./images/step4_architecture.png)
# MAGIC
# MAGIC Use `False` on Free Edition (every catalog there is on default storage, which Lakehouse Sync doesn't support), and
# MAGIC before step 5, which reads the same Unity Catalog catalog with a Real-Time warehouse. Everything from (2) on is the
# MAGIC same either way. **You can switch** and re-run this notebook: it moves the pipeline to the other source and fully
# MAGIC refreshes it once. The catalog stays registered.
# MAGIC
# MAGIC ## With `USE_CDF_PIPELINES = False`: just Run all
# MAGIC The third code cell registers the catalog for you (or reuses one you registered by hand in step 2).
# MAGIC
# MAGIC ## With `USE_CDF_PIPELINES = True`: first turn on Lakehouse Sync in the Lakebase UI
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
# MAGIC    * **Destination schema**: your `CDF_SCHEMA`
# MAGIC 5. Start it. The sync takes a snapshot of every table in `ecommerce`, then keeps streaming changes.
# MAGIC 6. Come back and run the rest of the notebook (**Run all** is fine): it waits for the history tables to appear.
# MAGIC
# MAGIC One sync covers the whole Postgres schema, including tables you add later. Changing a synced table's columns makes
# MAGIC the sync re-snapshot that table's history, which streaming tables downstream can't follow without a full refresh.
# MAGIC That's why `app/db/schema.sql` already has every column the later steps use.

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
elif USE_CDF_PIPELINES:
    # 01 only creates the change feed schema with USE_CDF_PIPELINES = True, so create it here if you switched later.
    spark.sql(f"CREATE SCHEMA IF NOT EXISTS `{CATALOG}`.`{CDF_SCHEMA}` "
              f"COMMENT 'Lakehouse Sync change feed of the DataCart app (step 4), for {USER_EMAIL}. Safe to delete.'")
if USE_CDF_PIPELINES and target["pg_version"] and target["pg_version"] < 17:
    problems.append(f"Your project runs Postgres {target['pg_version']}; Lakehouse Sync needs Postgres 17.")
with pg_connect(target) as conn:
    identity = dict(conn.execute(
        "SELECT c.relname, c.relreplident FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE n.nspname = %s AND c.relkind = 'r'", (PG_SCHEMA,)).fetchall())
missing = [t for t in APP_TABLES if t not in identity]
not_full = [t for t, r in identity.items() if r != "f"]
if missing:
    problems.append(f"Tables missing in Lakebase: {missing}. Run 02_seed_lakebase.")
if not_full and USE_CDF_PIPELINES:
    problems.append(f"REPLICA IDENTITY is not FULL on {not_full}. Run 02_seed_lakebase (step 2.3) again.")

if not USE_CDF_PIPELINES:
    print(f"USE_CDF_PIPELINES = False: your Lakebase database is registered in Unity Catalog as {LAKEBASE_CATALOG}.\n")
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
# MAGIC ### 4.1 Look at Lakebase from the lakehouse
# MAGIC **`USE_CDF_PIPELINES = False`:** the cell queries the live Postgres tables through the Lakebase catalog, from Spark,
# MAGIC with no copy job. (Reading each table once also refreshes Unity Catalog's metadata for it, which step 5 relies on.)
# MAGIC
# MAGIC **`USE_CDF_PIPELINES = True`:** it waits for the change feed. After you click **Start sync**, one Delta table per
# MAGIC Postgres table appears in `<CATALOG>.<CDF_SCHEMA>`, named
# MAGIC `lb_<table>_history`. Each row is one change, with the table's columns plus:
# MAGIC
# MAGIC | Column | Meaning |
# MAGIC |---|---|
# MAGIC | `_pg_change_type` | `insert`, `update_preimage` (row before an update), `update_postimage` (row after), `delete` |
# MAGIC | `_pg_lsn` | Postgres log sequence number: the order changes happened in |
# MAGIC | `_pg_xid` | Postgres transaction ID |
# MAGIC | `_timestamp`, `_sort_by` | When the sync processed the change, and a monotonic sort key |
# MAGIC
# MAGIC ![With USE_CDF_PIPELINES = True: an insert and two updates on ecommerce.inventory become five rows in lb_inventory_history; the pipeline drops the update_preimage rows, and AUTO CDC keyed by product_id and sequenced by LSN keeps the newest version, matching Postgres](./images/step4_change_feed.png)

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


if not USE_CDF_PIPELINES:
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
# MAGIC ![Pipeline datasets: the source feeds five current-state streaming tables; the product_insights materialized view joins all five; review_sentiment runs ai_analyze_sentiment, as a materialized view over reviews_current by default or a streaming table on lb_reviews_history with USE_CDF_PIPELINES = True; both gold tables sync back to Lakebase](./images/step4_pipeline_dag.png)
# MAGIC
# MAGIC | File | Dataset | What it does |
# MAGIC |---|---|---|
# MAGIC | `lakehouse_sync/products_current.sql`, `inventory_current.sql`, `orders_current.sql`, `order_items_current.sql`, `reviews_current.sql` | streaming tables `<table>_current` | `AUTO CDC` replays the change feed in LSN order: inserts and updates upsert, deletes remove. One row per key, the same as Postgres right now. **Incremental**: each update reads only the new changes. |
# MAGIC | `product_insights.sql` | materialized view `product_insights` | Analytics and stats per product: units and revenue (all time and last 30 days), sales rank, stock on hand and stock state, average rating. |
# MAGIC | `lakehouse_sync/review_sentiment.sql` | streaming table `review_sentiment` | Runs **`ai_analyze_sentiment`** on each new or edited review as it streams in, so each review is analyzed once. |
# MAGIC
# MAGIC With `USE_CDF_PIPELINES = False` the pipeline uses `pipeline/lakebase_catalog/` instead of `pipeline/lakehouse_sync/`:
# MAGIC
# MAGIC | File | Dataset | What it does |
# MAGIC |---|---|---|
# MAGIC | `lakebase_catalog/current_tables.py` | streaming tables `<table>_current` | `AUTO CDC FROM SNAPSHOT` reads each Postgres table through the Lakebase catalog, compares it with the last snapshot and applies only the differences. Same tables as above. |
# MAGIC | `lakebase_catalog/review_sentiment.sql` | materialized view `review_sentiment` | `ai_analyze_sentiment` over `reviews_current`, recomputed on each update (~250 reviews). |
# MAGIC
# MAGIC The pipeline gets two parameters, `source_catalog` and `source_schema`, which point it at the Lakebase catalog
# MAGIC and the `ecommerce` schema (or, with `USE_CDF_PIPELINES = True`, at your change feed).
# MAGIC It runs on **serverless** compute, triggered (not continuous): each update processes what is new, then stops.
# MAGIC
# MAGIC **Switched `USE_CDF_PIPELINES` since the last run?** The cell points the existing pipeline at the other folder and
# MAGIC runs one **full refresh**, because the `<table>_current` streaming tables can't continue from the other source's
# MAGIC checkpoints. `review_sentiment` is a materialized view in one mode and a streaming table in the other, and a
# MAGIC pipeline can't change a table's type, so the cell drops it first (and its synced copy, which 4.4 recreates). The
# MAGIC pipeline remembers which source its tables were built from (`datacart.built_for`), so if the refresh fails you
# MAGIC can simply re-run the cell.

# COMMAND ----------


BUILT_FOR = "datacart.built_for"  # the source the pipeline's tables were last fully built from
MODE = PIPELINE_MODES[USE_CDF_PIPELINES]


def pipeline_spec(built_for):
    files = [f"{PIPELINE_SOURCE_PATH}/{f}" for f in sorted(os.listdir(PIPELINE_SOURCE_PATH)) if f.endswith(".sql")]
    files += [f"{PIPELINE_MODE_PATH}/{f}" for f in sorted(os.listdir(PIPELINE_MODE_PATH)) if f.endswith((".sql", ".py"))]
    source = {"source_catalog": CATALOG, "source_schema": CDF_SCHEMA} if USE_CDF_PIPELINES else \
             {"source_catalog": LAKEBASE_CATALOG, "source_schema": PG_SCHEMA}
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
        "configuration": {**source, BUILT_FOR: built_for},
    }


def find_pipeline():
    found = api("GET", "/api/2.0/pipelines", query={"filter": f"name LIKE '{PIPELINE_NAME}'"}).get("statuses") or []
    return found[0]["pipeline_id"] if found else None


def start_update(pipeline_id, full_refresh=False):
    """Start an update. If one is already running (an automatic retry after a failure, or a click in the UI), stop it
    first: this notebook's update is the one that should run."""
    for _ in range(10):
        try:
            return retry_until_ready(lambda: api("POST", f"/api/2.0/pipelines/{pipeline_id}/updates",
                                                 body={"full_refresh": full_refresh}), what="pipeline")["update_id"]
        except Exception as e:
            if "active update" not in str(e).lower():
                raise
            print("Another update of the pipeline is running (an automatic retry, or a click in the UI). Stopping it first...")
            api("POST", f"/api/2.0/pipelines/{pipeline_id}/stop")
            for _ in range(60):
                if api("GET", f"/api/2.0/pipelines/{pipeline_id}").get("state") == "IDLE":
                    break
                time.sleep(5)
    raise RuntimeError("Could not start a pipeline update. Open the pipeline page, stop the running update, and re-run this cell.")


def run_pipeline(pipeline_id, timeout_s=2400, poll_s=20, full_refresh=False):
    update_id = start_update(pipeline_id, full_refresh)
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


def reset_review_sentiment():
    """Drop review_sentiment if it has the other mode's type (MV vs streaming table), and its synced copy with it."""
    want = "STREAMING_TABLE" if USE_CDF_PIPELINES else "MATERIALIZED_VIEW"
    row = spark.sql(f"SELECT table_type FROM `{CATALOG}`.information_schema.tables "
                    f"WHERE table_schema = '{GOLD_SCHEMA}' AND table_name = '{SENTIMENT_TABLE}'").first()
    if row is None or row.table_type == want:
        return
    try:
        w.postgres.delete_synced_table(name=f"synced_tables/{CATALOG}.{GOLD_SCHEMA}.{SENTIMENT_TABLE}_synced").wait()
        print(f"Deleted synced table {GOLD_SCHEMA}.{SENTIMENT_TABLE}_synced (4.4 recreates it)")
    except NotFound:
        pass
    kind = "MATERIALIZED VIEW" if row.table_type == "MATERIALIZED_VIEW" else "TABLE"
    spark.sql(f"DROP {kind} IF EXISTS `{CATALOG}`.`{GOLD_SCHEMA}`.{SENTIMENT_TABLE}")
    print(f"Dropped {row.table_type.lower().replace('_', ' ')} {GOLD_SCHEMA}.{SENTIMENT_TABLE} (rebuilt as a "
          f"{want.lower().replace('_', ' ')})")


pipeline_id = find_pipeline()
switched = False
if pipeline_id:
    current = api("GET", f"/api/2.0/pipelines/{pipeline_id}").get("spec") or {}
    if current.get("catalog") and current["catalog"] != CATALOG:
        raise RuntimeError(f"{PIPELINE_NAME} writes to catalog {current['catalog']}, and a pipeline can't move catalogs. "
                           f"Set CATALOG = \"{current['catalog']}\" in workshop_variables, or run 99_cleanup first.")
    config = current.get("configuration") or {}
    built_for = config.get(BUILT_FOR) or PIPELINE_MODES[config.get("source_catalog") != LAKEBASE_CATALOG]
    switched = built_for != MODE
    if switched:
        print(f"USE_CDF_PIPELINES changed: the tables were built from pipeline/{built_for}/, now pipeline/{MODE}/. "
              "This update is a full refresh.")
        reset_review_sentiment()
    # Keep the old built_for until the full refresh succeeds, so a failed refresh is retried on the next run.
    api("PUT", f"/api/2.0/pipelines/{pipeline_id}", body={**pipeline_spec(built_for), "id": pipeline_id})
    print(f"Updated pipeline {PIPELINE_NAME} ({pipeline_id})")
else:
    pipeline_id = api("POST", "/api/2.0/pipelines", body=pipeline_spec(MODE))["pipeline_id"]
    print(f"Created pipeline {PIPELINE_NAME} ({pipeline_id})")
show_link("Pipeline", f"{WORKSPACE_HOST}/pipelines/{pipeline_id}")
run_pipeline(pipeline_id, full_refresh=switched)
if switched:
    api("PUT", f"/api/2.0/pipelines/{pipeline_id}", body={**pipeline_spec(MODE), "id": pipeline_id})
    print(f"{PIPELINE_NAME} is now built from pipeline/{MODE}/.")

# COMMAND ----------

# MAGIC %md
# MAGIC ### 4.3 Look at what it built
# MAGIC `orders_current` matches Postgres row for row, even though it was built from snapshots (or, with
# MAGIC `USE_CDF_PIPELINES = True`, from a log of changes).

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
# MAGIC review now has a sentiment. (With `USE_CDF_PIPELINES = False` there is nothing to wait for: the pipeline reads Postgres directly.)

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


if USE_CDF_PIPELINES:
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
# MAGIC **Next:** `05_ltap_command_centre` (needs the Lakehouse//RT Beta), or `99_cleanup` when you have finished.
