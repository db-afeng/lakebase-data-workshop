# Databricks notebook source
# /// script
# [tool.databricks.environment]
# environment_version = "6"
# ///
# MAGIC %md
# MAGIC # Step 3: point the app at Lakebase with a feature flag (~6 min, mostly waiting)
# MAGIC
# MAGIC ![The workshop map: Lakebase project (0), the app on PGlite (1), seeded Lakebase tables (2), the app on Lakebase (3), the lakehouse loop with a pipeline and synced tables (4), live analytics with a Real-Time warehouse (5) and simulated traffic (6), with step 3 highlighted](./images/workshop_step3.png)
# MAGIC
# MAGIC The app code from step 1 already speaks Postgres. One environment variable decides where that Postgres is:
# MAGIC
# MAGIC | `USE_LAKEBASE` | Storage | What happens to your data on restart |
# MAGIC |---|---|---|
# MAGIC | `false` (step 1) | PGlite, in memory inside the app | Lost |
# MAGIC | `true` (this notebook) | Your Lakebase project, through the AppKit `lakebase()` plugin | Kept |
# MAGIC
# MAGIC ![Step 3: the same routes and SQL behind one Db interface. With USE_LAKEBASE=false it uses PGlite inside the process and loses data on restart; with USE_LAKEBASE=true it uses the AppKit lakebase() plugin's pool, as the service principal with a fresh OAuth token per connection, and data survives restarts](./images/step3_feature_flag.png)
# MAGIC
# MAGIC Look at `app/server/server.ts`: with the flag on, the app registers AppKit's `lakebase()` plugin, which opens a
# MAGIC connection pool as the app's **service principal**, minting a fresh OAuth token for every new connection. The routes
# MAGIC and the SQL do not change.
# MAGIC
# MAGIC This notebook gives the service principal access to your database, then **redeploys the same code through the Apps
# MAGIC API with the flag flipped**.
# MAGIC
# MAGIC **Action:** **Run all**. While the app redeploys (~3-5 min), the presenter covers autoscaling and branching.

# COMMAND ----------

# MAGIC %pip install -q "psycopg[binary]>=3.2"
# MAGIC %restart_python

# COMMAND ----------

# MAGIC %run ./_workshop_config

# COMMAND ----------

# MAGIC %md
# MAGIC ### 3.1 Check the starting point
# MAGIC Your app from step 1 must exist, and step 2 must have seeded Lakebase.

# COMMAND ----------

target = lakebase_target(PROJECT_NAME, BRANCH)
app = get_app()
if not app:
    raise RuntimeError(f"App {APP_NAME} not found. Run 01_workshop_setup first.")
with pg_connect(target) as conn:
    found = conn.execute("SELECT to_regclass(%s)", (f"{PG_SCHEMA}.products",)).fetchone()[0]
    n_products = conn.execute(f"SELECT count(*) FROM {PG_SCHEMA}.products").fetchone()[0] if found else 0
if not n_products:
    raise RuntimeError(f"{PG_SCHEMA}.products is empty or missing on {target['branch']}. Run 02_seed_lakebase first.")
has_lakebase = any(r.get("postgres") for r in app.get("resources") or [])
print(f"App {APP_NAME}: {(app.get('app_status') or {}).get('state')}, Lakebase resource attached: {'yes' if has_lakebase else 'no (PGlite)'}")
print(f"Lakebase {target['branch']}: {n_products} products in {PG_SCHEMA}.products")

# COMMAND ----------

# MAGIC %md
# MAGIC ### 3.2 Give the app access to your Lakebase database
# MAGIC 1. Add a **`postgres` resource** to the app (branch + database, `CAN_CONNECT_AND_CREATE`). The platform creates a
# MAGIC    Postgres login for the app's service principal and injects `PGHOST`, `PGDATABASE`, `PGUSER`, ... into the app.
# MAGIC 2. Give the service principal `CAN_USE` on the project.
# MAGIC 3. **You** own the tables (you created them in step 2), so you grant the app's login exactly what it needs on schema
# MAGIC    `ecommerce`: read and write rows and use the ID sequences. Nothing else: no `DROP`, no `ALTER`.

# COMMAND ----------

set_app_resources([{
    "name": "postgres",
    "postgres": {"branch": target["branch"], "database": target["database"], "permission": "CAN_CONNECT_AND_CREATE"},
}])
sp = wait_for_app_sp()
api("PATCH", f"/api/2.0/permissions/database-projects/{target['project_id']}",
    body={"access_control_list": [{"service_principal_name": sp, "permission_level": "CAN_USE"}]})
ensure_app_role(target, sp)
with pg_connect(target) as conn:
    grant_schema(conn, PG_SCHEMA, sp)
    grants = pg_query(conn, "SELECT table_name, string_agg(privilege_type, ', ' ORDER BY privilege_type) AS privileges "
                            "FROM information_schema.role_table_grants WHERE grantee = %s AND table_schema = %s "
                            "GROUP BY 1 ORDER BY 1", (sp, PG_SCHEMA))
print(f"App service principal {sp} on {target['branch']}:")
display(grants)

# COMMAND ----------

# MAGIC %md
# MAGIC ### 3.3 Redeploy with the flag flipped
# MAGIC Same source folder, same `app.yaml` command. Only the environment in the deployment request changes:
# MAGIC
# MAGIC ```
# MAGIC POST /api/2.0/apps/<your app>/deployments
# MAGIC {"source_code_path": "<this folder>/app", "mode": "SNAPSHOT",
# MAGIC  "env_vars": [{"name": "USE_LAKEBASE",      "value": "true"},
# MAGIC               {"name": "LAKEBASE_ENDPOINT", "value": "projects/<project>/branches/<branch>/endpoints/<endpoint>"},
# MAGIC               {"name": "ANALYTICS_SCHEMA",  "value": "<GOLD_SCHEMA>"}]}
# MAGIC ```
# MAGIC `LAKEBASE_ENDPOINT` tells the plugin which compute to mint tokens for. The connection details (`PGHOST`, ...) come
# MAGIC from the `postgres` resource. To switch back, redeploy with `USE_LAKEBASE=false`.

# COMMAND ----------

env = app_env(target)
print(json.dumps(env, indent=2))
deployment = deploy_app(env)
show_link("App (manage)", f"{WORKSPACE_HOST}/apps/{APP_NAME}")

# COMMAND ----------

# MAGIC %md
# MAGIC ## While the app redeploys (presenter, in the Lakebase UI)
# MAGIC Nothing to run here. Follow along in **Lakebase** (app switcher): the compute's autoscaling range and scale-to-zero,
# MAGIC then **branching**: a copy-on-write clone of the whole database in seconds, for testing or recovery.

# COMMAND ----------

# MAGIC %md
# MAGIC ### 3.4 Wait for the deployment, then open the app

# COMMAND ----------

app = wait_for_deployment(deployment["deployment_id"])
show_link("DataCart (open)", app.get("url"))

# COMMAND ----------

# MAGIC %md
# MAGIC ### 3.5 Hands on: data that survives
# MAGIC 1. Open the app. The header badge now says **Lakebase · `<project>/<branch>`**.
# MAGIC 2. Place an order and write a review, as in step 1.
# MAGIC 3. Run the next cell: your order and your review are in Lakebase, and the app's own connections show up in Postgres.
# MAGIC 4. **Stop** and **Start** the app on its manage page. Your order is still there.
# MAGIC 5. There is no **Insights** tab and no sentiment on reviews yet. The app looks for them in `GOLD_SCHEMA` and hides
# MAGIC    them until step 4 syncs them back from the lakehouse.

# COMMAND ----------

with pg_connect(target) as conn:
    print("Latest orders in Lakebase:")
    display(pg_query(conn, f"""
        SELECT o.id, c.email, o.status, o.total, o.created_at FROM {PG_SCHEMA}.orders o
        JOIN {PG_SCHEMA}.customers c ON c.id = o.customer_id ORDER BY o.created_at DESC LIMIT 5"""))
    print("Latest reviews in Lakebase:")
    display(pg_query(conn, f"""
        SELECT r.id, p.name AS product, r.rating, r.title, r.created_at FROM {PG_SCHEMA}.reviews r
        JOIN {PG_SCHEMA}.products p ON p.id = r.product_id ORDER BY r.created_at DESC LIMIT 5"""))
    sessions = pg_query(conn, "SELECT usename AS login, count(*) AS connections, max(backend_start) AS newest "
                              "FROM pg_stat_activity WHERE usename = %s GROUP BY 1", (sp,))
print("The app's service principal is connected to Postgres:" if not sessions.empty else "No app connections yet: open the app, then re-run this cell.")
if not sessions.empty:
    display(sessions)

# COMMAND ----------

# MAGIC %md
# MAGIC **Next:** `04_lakebase_to_lakehouse`.
