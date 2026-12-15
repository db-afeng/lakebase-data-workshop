# Databricks notebook source
# /// script
# [tool.databricks.environment]
# environment_version = "6"
# ///
# MAGIC %md
# MAGIC # Step 5: live analytics on the app's own tables (LTAP) (~15 min)
# MAGIC
# MAGIC Steps 1-4 moved data **between** Postgres and Delta. This step moves none. A **Real-Time (Lakehouse//RT) SQL
# MAGIC warehouse** runs analytical SQL straight on the storefront's live Lakebase tables and joins them with Delta
# MAGIC tables in the same statement. Each query sees every transaction committed before it started. There is no CDC, no
# MAGIC sync job and no pipeline in between. This is **LTAP**: transactions and analytics on the same data.
# MAGIC
# MAGIC ![Step 5 architecture: the storefront and the traffic notebook write to Lakebase; a Real-Time warehouse joins the live tables with Delta; the Command Centre app pushes the results to every browser](./images/ltap_architecture.svg)
# MAGIC
# MAGIC | Part | What happens |
# MAGIC |---|---|
# MAGIC | 5.1 | Build the mock ERP, CRM, ad-platform and sales-history Delta tables |
# MAGIC | 5.2 | Create the Real-Time warehouse, or check the one you created by hand |
# MAGIC | 5.3 | Run your first LTAP query, and watch a new order show up in it |
# MAGIC | 5.4 | Deploy the **DataCart Command Centre** app, then start traffic with `06_ltap_traffic` |
# MAGIC
# MAGIC Nothing here changes your Lakebase tables: step 2 already created everything the Command Centre reads (sales
# MAGIC channels, campaigns, purchase orders, 50,000 simulated shoppers), and step 4 registered the database in Unity Catalog.
# MAGIC
# MAGIC **Prerequisites**
# MAGIC * Steps 1-4 are done, with `USE_CDF_PIPELINES = False` in step 4 (that registers the catalog this step reads).
# MAGIC * The workspace is enrolled in the **Lakehouse//RT** and **Lakebase LTAP** Betas. Not available on Free Edition.
# MAGIC * `CATALOG` must **not** use default storage (Lakehouse//RT can't read default-storage tables).
# MAGIC
# MAGIC Names come from `workshop_variables` (step 5 section). **Action:** **Run all**, then read along.

# COMMAND ----------

# MAGIC %pip install -q "psycopg[binary]>=3.2"
# MAGIC %restart_python

# COMMAND ----------

# MAGIC %run ./_workshop_config

# COMMAND ----------

# MAGIC %run ./_ltap_config

# COMMAND ----------

# MAGIC %md
# MAGIC ### Check the starting point

# COMMAND ----------

if USE_CDF_PIPELINES:
    raise RuntimeError(
        f"Step 5 reads Lakebase through the Unity Catalog catalog {LAKEBASE_CATALOG}, which step 4 registers with "
        "USE_CDF_PIPELINES = False. Set USE_CDF_PIPELINES = False in workshop_variables, re-run 04_lakebase_to_lakehouse "
        "(switching is safe: it fully refreshes the pipeline once), then run this notebook again.")
if not CATALOG:
    raise RuntimeError("Set CATALOG in workshop_variables (a catalog that does not use default storage).")
if not spark.sql(f"SHOW CATALOGS LIKE '{LAKEBASE_CATALOG}'").count():
    raise RuntimeError(f"Catalog {LAKEBASE_CATALOG} doesn't exist yet: run 04_lakebase_to_lakehouse first.")
target = lakebase_target(PROJECT_NAME, BRANCH)
with pg_connect(target) as conn:
    have = {r[0] for r in conn.execute(
        "SELECT table_name FROM information_schema.tables WHERE table_schema = %s", (PG_SCHEMA,)).fetchall()}
    has_ltap_columns = conn.execute(
        "SELECT count(*) FROM information_schema.columns WHERE table_schema = %s "
        "AND (table_name, column_name) IN (('orders', 'campaign_id'), ('order_items', 'created_at'), ('products', 'sku'))",
        (PG_SCHEMA,)).fetchone()[0] == 3
    n_sim = conn.execute(f"SELECT count(*) FROM {PG_SCHEMA}.customers WHERE id BETWEEN %s AND %s",
                         (SIM_CUSTOMER_MIN, SIM_CUSTOMER_MAX)).fetchone()[0] if "customers" in have else 0
missing = [t for t in APP_TABLES if t not in have]
if missing or not has_ltap_columns:
    raise RuntimeError(f"Your {PG_SCHEMA} tables don't have what step 5 reads ({missing or 'columns for step 5'}). "
                       "They come from an older 02_seed_lakebase: run 99_cleanup, then steps 0-4 again.")
if n_sim < N_SIM_CUSTOMERS:
    raise RuntimeError(f"Only {n_sim:,} of {N_SIM_CUSTOMERS:,} simulated shoppers in Lakebase: re-run 02_seed_lakebase.")
storefront = get_app(APP_NAME)
print(f"Lakebase   : {target['branch']} ({target['host']}), read through catalog {LAKEBASE_CATALOG}")
print(f"Storefront : {APP_NAME} " + ("found" if storefront else "NOT FOUND (step 5 still works; the storefront tile will stay empty)"))
print(f"Will create: schema {CATALOG}.{LTAP_SCHEMA}, "
      + (f"use warehouse {RT_WAREHOUSE_ID}" if RT_WAREHOUSE_ID else f"warehouse {RT_WAREHOUSE_NAME}")
      + f", app {COMMAND_CENTRE_APP_NAME}")

# COMMAND ----------

# MAGIC %md
# MAGIC ## 5.1 The "other systems": mock lakehouse tables
# MAGIC
# MAGIC A real business doesn't keep everything in its app database. These four Delta tables play the systems the
# MAGIC Command Centre joins with live orders:
# MAGIC
# MAGIC | Table | Pretends to be | Joins live data on |
# MAGIC |---|---|---|
# MAGIC | `erp_product_costs` | ERP item master: standard cost, supplier, lead time | `order_items.product_id`, `inventory.product_id` |
# MAGIC | `crm_customers` | CRM: loyalty tier, segment, region | `orders.customer_id` |
# MAGIC | `marketing_campaigns` | Ad platform: channel and daily budget per campaign | `orders.campaign_id` |
# MAGIC | `sales_history_minute` | Legacy data warehouse: 400 days of sales by minute and category | date, minute of day, category |
# MAGIC
# MAGIC They are generated with SQL (about 30 seconds; the history is about 3.5M rows). The history is calibrated to the
# MAGIC traffic in step 6, so "vs last year" reads like a healthy business and a flash sale stands out.

# COMMAND ----------

spark.sql(f"CREATE SCHEMA IF NOT EXISTS {LAKEHOUSE} COMMENT 'DataCart workshop step 5: mock ERP / CRM / marketing / sales history'")
for table, ddl in lakehouse_tables(LAKEHOUSE).items():
    t0 = time.time()
    spark.sql(ddl)
    n = spark.table(f"{LAKEHOUSE}.{table}").count()
    print(f"{CATALOG}.{LTAP_SCHEMA}.{table:22s} {n:>10,} rows ({time.time() - t0:.0f}s)")
show_link("Mock lakehouse tables (Catalog Explorer)", catalog_explorer_url(CATALOG, LTAP_SCHEMA))

# COMMAND ----------

# MAGIC %md
# MAGIC ## 5.2 The Real-Time (Lakehouse//RT) warehouse
# MAGIC
# MAGIC A Real-Time warehouse is a serverless SQL warehouse type built for low-latency queries. On a Lakebase catalog it
# MAGIC asks Postgres for a snapshot and then reads **Lakebase storage** directly, not Postgres compute, so analytics
# MAGIC don't compete with checkouts for CPU.
# MAGIC
# MAGIC **Created one by hand?** **SQL Warehouses** > **Create SQL warehouse** > type **Real-Time** (size `Small` is plenty).
# MAGIC Copy its ID from the warehouse's **Overview** tab into `RT_WAREHOUSE_ID` in `workshop_variables`. The cell checks
# MAGIC that it's a Real-Time warehouse you can manage (5.4 grants the Command Centre `CAN_USE` on it), and starts it if
# MAGIC it's stopped.
# MAGIC
# MAGIC **Left `RT_WAREHOUSE_ID` empty?** The cell creates `RT_WAREHOUSE_NAME` through the API (`warehouse_type: REALTIME`),
# MAGIC or reuses it if it's already there.
# MAGIC
# MAGIC Real-Time warehouses only run queries: no DDL, no `CREATE TABLE AS`, no `GRANT`. That's why 5.1 used the
# MAGIC notebook's serverless compute.

# COMMAND ----------


def warehouse_info(warehouse_id):
    return api("GET", f"/api/2.0/sql/warehouses/{warehouse_id}")


if RT_WAREHOUSE_ID:
    from databricks.sdk.errors import BadRequest

    try:
        wh = warehouse_info(RT_WAREHOUSE_ID)
    except (NotFound, BadRequest):  # unknown ID, or not shaped like a warehouse ID
        raise RuntimeError(f"No SQL warehouse with ID '{RT_WAREHOUSE_ID}'. Copy the ID from the warehouse's Overview tab "
                           "(SQL Warehouses > your warehouse), or set RT_WAREHOUSE_ID = \"\" to create one.") from None
    if wh.get("warehouse_type") != "REALTIME":
        raise RuntimeError(f"Warehouse '{wh.get('name')}' ({RT_WAREHOUSE_ID}) is a {wh.get('warehouse_type')} warehouse, "
                           "not Real-Time. Create one with type Real-Time and use its ID, or set RT_WAREHOUSE_ID = \"\" "
                           "to have this cell create one.")
    try:
        api("GET", f"/api/2.0/permissions/sql/warehouses/{RT_WAREHOUSE_ID}")  # readable only with CAN_MANAGE
    except Exception as e:
        raise RuntimeError(f"You can't manage warehouse '{wh.get('name')}' ({str(e)[:120]}). 5.4 grants the Command "
                           "Centre CAN_USE on it, which needs CAN_MANAGE: ask its owner, or use your own warehouse.") from None
    print(f"Using your Real-Time warehouse '{wh['name']}' ({RT_WAREHOUSE_ID}, {wh.get('cluster_size')}).")
else:
    found = find_warehouse(RT_WAREHOUSE_NAME)
    if found is None:
        print(f"Creating Real-Time warehouse {RT_WAREHOUSE_NAME} ({RT_WAREHOUSE_SIZE}) ...")
        created = api("POST", "/api/2.0/sql/warehouses", body={
            "name": RT_WAREHOUSE_NAME, "warehouse_type": "REALTIME", "cluster_size": RT_WAREHOUSE_SIZE,
            "min_num_clusters": 1, "max_num_clusters": 1, "auto_stop_mins": 30,
            "enable_serverless_compute": True, "enable_photon": True,
        })
        wh = warehouse_info(created["id"])
    else:
        wh = warehouse_info(found.id)
        if wh.get("warehouse_type") != "REALTIME":
            raise RuntimeError(f"{RT_WAREHOUSE_NAME} exists but is a {wh.get('warehouse_type')} warehouse. "
                               "Set RT_WAREHOUSE_NAME to another name, or put a Real-Time warehouse's ID in RT_WAREHOUSE_ID.")
        print(f"Warehouse {RT_WAREHOUSE_NAME} already exists.")
RT_WAREHOUSE = wh["id"]
start = time.time()
while (state := warehouse_info(RT_WAREHOUSE).get("state")) != "RUNNING":
    if state in ("STOPPED", "STOPPING"):
        w.warehouses.start(RT_WAREHOUSE)
    print(f"[{int(time.time() - start)}s] {wh['name']}: {state}")
    time.sleep(10)
print(f"{wh['name']} ({RT_WAREHOUSE}) is a RUNNING Real-Time warehouse")
show_link("Warehouse", f"{WORKSPACE_HOST}/sql/warehouses/{RT_WAREHOUSE}")

# COMMAND ----------

# MAGIC %md
# MAGIC ## 5.3 Your first LTAP query
# MAGIC
# MAGIC Gross margin by category. The revenue comes from **live Postgres rows** and the cost from the **ERP's Delta
# MAGIC table**, in one statement on the Real-Time warehouse. You can paste it into the SQL editor with the warehouse
# MAGIC selected, and re-run it while step 6 is running to watch it move.
# MAGIC
# MAGIC The first statements after the warehouse starts can fail with `TABLE_OR_VIEW_NOT_FOUND` while it picks up the
# MAGIC catalog's metadata. The cell retries.

# COMMAND ----------

MARGIN_SQL = f"""SELECT e.category,
       count(DISTINCT i.order_id)                                                 AS orders,
       sum(i.line_total)                                                          AS revenue,
       round(100 * (sum(i.line_total) - sum(i.quantity * e.unit_cost)) / sum(i.line_total), 1) AS margin_pct
  FROM {LIVE}.order_items i                                   -- Lakebase, live
  JOIN {LAKEHOUSE}.erp_product_costs e ON e.item_number = i.product_id   -- Delta
 GROUP BY e.category
 ORDER BY revenue DESC"""
print(MARGIN_SQL)
rows, ms = retry_until_ready(lambda: run_sql(RT_WAREHOUSE, MARGIN_SQL), what="Real-Time warehouse metadata",
                             timeout_s=600, poll_s=10, retry_if=lambda e: "NOT_FOUND" in str(e) or "not ready" in str(e).lower())
print(f"\n{ms:.0f} ms on {wh['name']} (from this notebook, including the API round trip)")
display(spark.createDataFrame(rows))

# COMMAND ----------

# MAGIC %md
# MAGIC ### Freshness: commit, then query
# MAGIC Place one order in Postgres (as a simulated shopper, through the same `place_order()` function step 6 uses), then
# MAGIC immediately ask the Real-Time warehouse for it. It's there on the first try, because every statement reads a
# MAGIC snapshot that includes every transaction committed before it started.

# COMMAND ----------

with pg_connect(target) as conn:
    product = conn.execute(f"SELECT product_id FROM {PG_SCHEMA}.inventory ORDER BY quantity DESC LIMIT 1").fetchone()[0]
    order_id = conn.execute("SELECT ecommerce.place_order(%s, %s::json, 'EML-WEEKLY', 'web')",
                            (SIM_CUSTOMER_MIN, json.dumps([{"p": product, "q": 1}]))).fetchone()[0]
    committed = conn.execute("SELECT created_at FROM ecommerce.orders WHERE id = %s", (order_id,)).fetchone()[0]
rows, ms = run_sql(RT_WAREHOUSE, f"""
    SELECT o.id, o.total, o.campaign_id, m.campaign_name, crm.loyalty_tier,
           unix_millis(current_timestamp()) - unix_millis(o.created_at) AS ms_since_commit
      FROM {LIVE}.orders o
      LEFT JOIN {LAKEHOUSE}.marketing_campaigns m ON m.campaign_id = o.campaign_id
      LEFT JOIN {LAKEHOUSE}.crm_customers crm ON crm.customer_id = o.customer_id
     WHERE o.id = {order_id}""")
print(f"Order {order_id} committed at {committed}; Real-Time query took {ms:.0f} ms and found {len(rows)} row(s):")
for r in rows:
    print(r)

# COMMAND ----------

# MAGIC %md
# MAGIC ## 5.4 Deploy the DataCart Command Centre
# MAGIC
# MAGIC `command_centre/` is an AppKit app (Node + React). One shared poller on the server runs the tile queries in
# MAGIC `command_centre/server/queries/*.sql` on the Real-Time warehouse and pushes results to every open browser over
# MAGIC server-sent events. The tiles are grouped into three statements (`groups.json`), and each statement reads one
# MAGIC Lakebase snapshot:
# MAGIC
# MAGIC | Group | Tiles | Runs |
# MAGIC |---|---|---|
# MAGIC | `live` | KPIs and fulfilment pipeline, revenue every 10 s vs last year, newest orders, orders from the storefront | back to back, at most every 1 s |
# MAGIC | `ops` | Stockout risk, category margin, return on ad spend, loyalty tier x region | every 3 s |
# MAGIC | `trend` | Daily revenue for 30 days: 29 days from the legacy DW plus today live | every 30 s |
# MAGIC
# MAGIC The cell creates the app with the warehouse as a resource (`CAN_USE`), grants its service principal `SELECT` in
# MAGIC Unity Catalog on the Lakebase catalog and the mock lakehouse schema, then deploys it (~3-5 min).

# COMMAND ----------

CC = COMMAND_CENTRE_APP_NAME
if not get_app(CC):
    print(f"Creating app {CC} ...")
    api("POST", "/api/2.0/apps", body={"name": CC, "description": "DataCart Command Centre: live ops on Lakebase via Lakehouse//RT (workshop step 5)"})
wait_for_app_compute(name=CC)
set_app_resources([{"name": "rt-warehouse", "description": "Real-Time warehouse that runs every Command Centre query",
                    "sql_warehouse": {"id": RT_WAREHOUSE, "permission": "CAN_USE"}}], name=CC)
cc_sp = wait_for_app_sp(name=CC)
for stmt in (f"GRANT USE CATALOG ON CATALOG `{LAKEBASE_CATALOG}` TO `{cc_sp}`",
             f"GRANT USE SCHEMA, SELECT ON SCHEMA {LIVE} TO `{cc_sp}`",
             f"GRANT USE CATALOG ON CATALOG `{CATALOG}` TO `{cc_sp}`",
             f"GRANT USE SCHEMA, SELECT ON SCHEMA {LAKEHOUSE} TO `{cc_sp}`"):
    spark.sql(stmt)
print(f"Service principal {cc_sp}: SELECT on {LAKEBASE_CATALOG}.{PG_SCHEMA} and {CATALOG}.{LTAP_SCHEMA}")

cc_env = {
    "RT_WAREHOUSE_ID": RT_WAREHOUSE,
    "LAKEBASE_CATALOG": LAKEBASE_CATALOG,
    "LAKEBASE_SCHEMA": PG_SCHEMA,
    "LAKEHOUSE_CATALOG": CATALOG,
    "LAKEHOUSE_SCHEMA": LTAP_SCHEMA,
    "DEMO_TIMEZONE": LTAP_TIMEZONE,
    "STOREFRONT_APP": APP_NAME,
    "SIM_CUSTOMER_MIN": SIM_CUSTOMER_MIN,
    "SIM_CUSTOMER_MAX": SIM_CUSTOMER_MAX,
}
dep = deploy_app(cc_env, name=CC, source_code_path=COMMAND_CENTRE_SOURCE_PATH)

# While it builds, make sure the warehouse can run every Command Centre statement (and time them).
values = template_values()
for group, tiles in tile_groups().items():
    _, ms = retry_until_ready(lambda tiles=tiles: run_sql(RT_WAREHOUSE, group_sql(tiles, values)),
                              what=f"'{group}' statement", timeout_s=600, poll_s=10,
                              retry_if=lambda e: "NOT_FOUND" in str(e) or "not ready" in str(e).lower())
    print(f"'{group}' statement ({', '.join(tiles)}): {ms:.0f} ms")

app = wait_for_deployment(dep["deployment_id"], name=CC)
show_link("DataCart Command Centre", app.get("url"))
show_link("DataCart storefront", (storefront or {}).get("url"))

# COMMAND ----------

# MAGIC %md
# MAGIC ## Now watch it live
# MAGIC
# MAGIC 1. **Start traffic.** Open `06_ltap_traffic` in a new tab and **Run all**. It stocks the shelves, fills in up to
# MAGIC    `TRAFFIC_BACKFILL_HOURS` of order history so "today" has no gap, then places `TRAFFIC_ORDERS_PER_SECOND` orders
# MAGIC    a second for `TRAFFIC_MINUTES`: carts fill and get abandoned, orders move through fulfilment, shelves are
# MAGIC    restocked, and the flash sales and stockout you scheduled in `workshop_variables` run on time.
# MAGIC 2. **Open the Command Centre** (link above). The freshness meter at the top shows **data age** (time since the
# MAGIC    newest order on screen was committed in Postgres) and **snapshot lag**.
# MAGIC 3. **Buy something.** Click **Open storefront**, add two items and check out. Your order appears in **From the
# MAGIC    storefront app** with the time it took to reach the dashboard. Nobody ran a pipeline.
# MAGIC 4. **Show SQL.** Flip **Show SQL** on any tile: `datacart_pg_<user>.ecommerce.*` (live Postgres rows) and
# MAGIC    `<CATALOG>.datacart_ltap_<user>.*` (Delta) in one statement, governed by Unity Catalog.
# MAGIC 5. **Flash sale.** When the traffic notebook prints `FLASH SALE`, watch the live chart jump above last year, the
# MAGIC    *Flash sale* campaign light up in return on ad spend, and long-lead SKUs turn amber in stockout risk.
# MAGIC 6. **Current state, not a change log.** Open carts and the fulfilment pipeline come from rows that are deleted
# MAGIC    (carts at checkout) and updated in place (order status). An append-only change stream can't give you those
# MAGIC    without merge logic. Here it's a `GROUP BY`.
# MAGIC
# MAGIC ### Good to know
# MAGIC * **Write volume costs read latency.** Real-Time reads of Lakebase merge recent changes that storage hasn't flushed
# MAGIC   yet, so a statement gets slower as writes pile up and speeds up again after each flush (about every 10 minutes).
# MAGIC   That's why traffic defaults to 15 orders/s. If the freshness meter turns amber late in a cycle, this is why.
# MAGIC * **Fewer Lakebase scans per statement** is the main lever, which is why the app groups its tiles. It also takes
# MAGIC   product names, prices and customer names from Delta, so Lakebase is only read for live facts.
# MAGIC * The Real-Time warehouse stops after 30 idle minutes. The Command Centre shows "Connecting…" for a moment while
# MAGIC   it wakes up, and it stops polling a minute after the last viewer leaves.
# MAGIC * If your Lakebase compute scales to zero, the first query after a quiet spell waits for it to wake.
# MAGIC
# MAGIC **Next:** `06_ltap_traffic`. When you're done, `99_cleanup` removes the app, the mock tables and the warehouse this
# MAGIC notebook created (a warehouse you set in `RT_WAREHOUSE_ID` is left alone).
