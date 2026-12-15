# Databricks notebook source
# /// script
# [tool.databricks.environment]
# environment_version = "6"
# ///
# MAGIC %md
# MAGIC # Step 2: put the DataCart data in Lakebase (~3 min)
# MAGIC
# MAGIC In step 1 the app kept its rows in PGlite and forgot them on restart. Here you create the **same tables** in your
# MAGIC Lakebase project and load the **same seed data**, from the very files the app uses: `app/db/schema.sql` and
# MAGIC `app/db/seed.sql`. In step 3 the app switches over.
# MAGIC
# MAGIC ![The workshop map: Lakebase project (0), the app on PGlite (1), seeded Lakebase tables (2), the app on Lakebase (3), the lakehouse loop with a pipeline and synced tables (4), live analytics with a Real-Time warehouse (5) and simulated traffic (6), with step 2 highlighted](./images/workshop_step2.png)
# MAGIC
# MAGIC | Table (Postgres schema `ecommerce`) | What goes in |
# MAGIC |---|---|
# MAGIC | `products`, `inventory` | 30 products in 6 categories, with stock levels (a few running low, one sold out) |
# MAGIC | `customers` | 40 shoppers. Every workshop participant becomes one more the first time they open the app. Plus 50,000 simulated shoppers for steps 5-6 |
# MAGIC | `orders`, `order_items` | ~600 orders over the last 120 days |
# MAGIC | `reviews` | ~250 reviews, some glowing and some not. Step 4 runs an AI function over them |
# MAGIC | `cart_items` | Empty: shoppers' carts |
# MAGIC | `purchase_orders` | Empty: restocking orders, raised by the traffic in step 6 |
# MAGIC
# MAGIC The schema already has what steps 5-6 use (sales channel and campaign on orders, SKUs, a sale time on order lines,
# MAGIC purchase orders, and three functions for the traffic notebook). The storefront ignores them. Creating them now means
# MAGIC the tables never change shape later, which matters once step 4 streams them with Lakehouse Sync.
# MAGIC
# MAGIC **You** create these tables (connected as your own Databricks identity), so you own them. In step 3 you grant the app's
# MAGIC service principal exactly what it needs.
# MAGIC
# MAGIC **Action:** **Run all**. Re-running is safe: rows that are already there (including changes made in the app) are kept.

# COMMAND ----------

# MAGIC %pip install -q "psycopg[binary]>=3.2"
# MAGIC %restart_python

# COMMAND ----------

# MAGIC %run ./_workshop_config

# COMMAND ----------

# MAGIC %run ./_ltap_config

# COMMAND ----------

# MAGIC %md
# MAGIC ### 2.1 Find your project
# MAGIC The notebook connects as you: it asks Lakebase for a short-lived OAuth token and uses it as the Postgres password.
# MAGIC No passwords are stored anywhere.

# COMMAND ----------

target = lakebase_target(PROJECT_NAME, BRANCH)
print(json.dumps({k: target[k] for k in ("project", "pg_version", "branch", "database", "endpoint", "host")}, indent=2))
with pg_connect(target) as conn:
    print(conn.execute("SELECT version()").fetchone()[0])

# COMMAND ----------

# MAGIC %md
# MAGIC ### 2.2 Create the tables and load the seed
# MAGIC Plain Postgres DDL (`CREATE TABLE IF NOT EXISTS ...`) and `INSERT ... ON CONFLICT DO NOTHING`, in one transaction.
# MAGIC The seed file ends by moving every `SERIAL` sequence past the seeded IDs, so new orders from the app get fresh IDs.

# COMMAND ----------

schema_sql = read_repo_file("app/db/schema.sql")
seed_sql = read_repo_file("app/db/seed.sql")

with pg_connect(target) as conn:
    with conn.transaction():
        conn.execute(schema_sql)
        before = {t: conn.execute(f"SELECT count(*) FROM {PG_SCHEMA}.{t}").fetchone()[0] for t in APP_TABLES}
        conn.execute(seed_sql)
        after = {t: conn.execute(f"SELECT count(*) FROM {PG_SCHEMA}.{t}").fetchone()[0] for t in APP_TABLES}
for t in APP_TABLES:
    print(f"{PG_SCHEMA}.{t:<16} {after[t] - before[t]:>5} inserted, {after[t]:>5} rows in total")

# COMMAND ----------

# MAGIC %md
# MAGIC ### 2.2b Simulated shoppers for steps 5-6
# MAGIC The traffic notebook in step 6 plays 50,000 shoppers. They get ids from 1,000,001, far above the seed customers and
# MAGIC anyone who signs in to the storefront (new shoppers continue after them), so step 5 can tell real orders from
# MAGIC simulated ones. The names are generated the same way as the mock CRM table in step 5, so the two line up.

# COMMAND ----------

with pg_connect(target) as conn:
    for stmt in pg_seed_statements():
        conn.execute(stmt)
    n_sim = conn.execute(f"SELECT count(*) FROM {PG_SCHEMA}.customers WHERE id BETWEEN %s AND %s",
                         (SIM_CUSTOMER_MIN, SIM_CUSTOMER_MAX)).fetchone()[0]
print(f"{n_sim:,} simulated customers (ids {SIM_CUSTOMER_MIN:,} to {SIM_CUSTOMER_MAX:,})")

# COMMAND ----------

# MAGIC %md
# MAGIC ### 2.3 Get the tables ready for the change feed (step 4 with `USE_CDF_PIPELINES = True`)
# MAGIC In step 4, **Lakehouse Sync** streams every insert, update and delete from these tables into Delta. It reads the
# MAGIC Postgres write-ahead log, and for each update it needs the *whole* old row, not just the primary key. That is what
# MAGIC `REPLICA IDENTITY FULL` tells Postgres to log. (With `USE_CDF_PIPELINES = False`, the default, step 4 reads
# MAGIC snapshots instead, so this isn't needed, but it does no harm and lets you switch later.)

# COMMAND ----------

with pg_connect(target) as conn:
    for t in APP_TABLES:
        conn.execute(f"ALTER TABLE {PG_SCHEMA}.{t} REPLICA IDENTITY FULL")
    display(pg_query(conn, """
        SELECT c.relname AS table_name,
               CASE c.relreplident WHEN 'f' THEN 'full' WHEN 'd' THEN 'default' WHEN 'i' THEN 'index' ELSE 'nothing' END AS replica_identity
        FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = %s AND c.relkind = 'r' ORDER BY 1""", (PG_SCHEMA,)))

# COMMAND ----------

# MAGIC %md
# MAGIC ### 2.4 Look at it
# MAGIC Lakebase is real Postgres: joins, aggregates and window functions all work, and this is the same SQL the app runs.

# COMMAND ----------

with pg_connect(target) as conn:
    display(pg_query(conn, f"""
        SELECT p.category, count(DISTINCT p.id) AS products, sum(oi.quantity) AS units_sold,
               round(sum(oi.line_total), 2) AS revenue
        FROM {PG_SCHEMA}.products p LEFT JOIN {PG_SCHEMA}.order_items oi ON oi.product_id = p.id
        GROUP BY 1 ORDER BY revenue DESC"""))
    display(pg_query(conn, f"""
        SELECT p.name, round(avg(r.rating), 2) AS avg_rating, count(*) AS reviews
        FROM {PG_SCHEMA}.reviews r JOIN {PG_SCHEMA}.products p ON p.id = r.product_id
        GROUP BY 1 ORDER BY avg_rating LIMIT 5"""))

# COMMAND ----------

# MAGIC %md
# MAGIC ## Optional, by hand: query Lakebase from Unity Catalog (~3 min)
# MAGIC Register your Lakebase database as a **catalog** in Unity Catalog, then query it like any other table, joined with Delta.
# MAGIC
# MAGIC 1. Open **Catalog** (Catalog Explorer), click **+** then **Create a catalog**.
# MAGIC 2. Name it with the catalog name printed below. Choose type **Lakebase Postgres**, then **Autoscaling**.
# MAGIC 3. Pick your project, the branch and the `databricks_postgres` database. Click **Create**.
# MAGIC 4. Open the **SQL editor**, choose a **serverless** SQL warehouse, and run the queries printed below.
# MAGIC
# MAGIC **Notice:** the catalog is read-only and every query runs against the live Postgres rows, with no copy job.
# MAGIC Creating a catalog needs `CREATE CATALOG` on the metastore. With `USE_CDF_PIPELINES = False` (the default), step 4
# MAGIC registers this catalog for you if it isn't there yet, and steps 4 and 5 read it. `99_cleanup` deletes it.

# COMMAND ----------

print(f"Catalog name : {LAKEBASE_CATALOG}")
print(f"Project      : {target['project_id']}   branch: {target['branch_id']}   database: {PG_DATABASE}\n")
print(f"""-- 1. Revenue by category, straight from Postgres
SELECT p.category, sum(oi.line_total) AS revenue
FROM {LAKEBASE_CATALOG}.{PG_SCHEMA}.order_items oi
JOIN {LAKEBASE_CATALOG}.{PG_SCHEMA}.products p ON p.id = oi.product_id
GROUP BY ALL ORDER BY revenue DESC;

-- 2. Orders per day over the last 30 days
SELECT date_trunc('DAY', created_at) AS day, count(*) AS orders
FROM {LAKEBASE_CATALOG}.{PG_SCHEMA}.orders
WHERE created_at >= current_timestamp() - INTERVAL 30 DAYS
GROUP BY ALL ORDER BY ALL;""")
show_link("Catalog Explorer", f"{WORKSPACE_HOST}/explore/data")

# COMMAND ----------

# MAGIC %md
# MAGIC **Next:** `03_redeploy_app_with_lakebase`.
