# Databricks notebook source
# /// script
# [tool.databricks.environment]
# environment_version = "6"
# ///
# MAGIC %md
# MAGIC # Step 1: workshop setup, and the DataCart app on PGlite (~6 min, mostly waiting)
# MAGIC
# MAGIC This notebook prepares the defaults every later step uses, then deploys the app you will work with all day.
# MAGIC
# MAGIC ![The workshop map: Lakebase project (0), the app on PGlite (1), seeded Lakebase tables (2), the app on Lakebase (3), the lakehouse loop with a pipeline and synced tables (4), live analytics with a Real-Time warehouse (5) and simulated traffic (6), with step 1 highlighted](./images/workshop_step1.png)
# MAGIC
# MAGIC 1. **Unity Catalog schemas** in your `CATALOG`:
# MAGIC    * `CDF_SCHEMA`: where Lakehouse Sync writes the app's change feed in step 4 (only with `USE_CDF_PIPELINES = True`). It must exist before you start the sync.
# MAGIC    * `GOLD_SCHEMA`: where the pipeline writes its tables, and where the synced tables back to Lakebase live.
# MAGIC 2. **The DataCart storefront**, a Databricks App built with [AppKit](https://developers.databricks.com/docs/appkit/v0/)
# MAGIC    (Node.js + React). Shoppers browse products, fill a cart, check out and write reviews.
# MAGIC
# MAGIC For now the app keeps its data in **PGlite**: a full Postgres compiled to WebAssembly, running *inside the app
# MAGIC process*. It starts empty, loads the seed data (`app/db/schema.sql`, `app/db/seed.sql`) and forgets everything on
# MAGIC restart. Real Postgres semantics, zero infrastructure, no durability. Step 3 moves the same app onto Lakebase.
# MAGIC
# MAGIC **Action:** set your values in `workshop_variables` (at least `CATALOG`), then **Run all**.

# COMMAND ----------

# MAGIC %run ./_workshop_config

# COMMAND ----------

# MAGIC %md
# MAGIC ### 1.1 Create the Unity Catalog schemas
# MAGIC Both are plain schemas. Lakehouse Sync needs its destination schema to exist already, and the catalog must not use
# MAGIC default storage (catalogs on default storage are not supported for Lakehouse Sync, or for step 5).
# MAGIC
# MAGIC `CDF_SCHEMA` is only created with `USE_CDF_PIPELINES = True` (Lakehouse Sync in step 4). With `False`, the default,
# MAGIC only `GOLD_SCHEMA` is created, in the `workspace` catalog unless you set another one. That's also the setting for
# MAGIC Free Edition, where every catalog is on default storage. (Switch later? Step 4 creates `CDF_SCHEMA` if it's missing.)

# COMMAND ----------

if not CATALOG:
    raise ValueError("Set CATALOG in workshop_variables first.")
schemas = [(GOLD_SCHEMA, "DataCart pipeline tables and synced tables (step 4)")]
if USE_CDF_PIPELINES:  # the change feed schema is only needed for Lakehouse Sync
    schemas.insert(0, (CDF_SCHEMA, "Lakehouse Sync change feed of the DataCart app (step 4)"))
for schema, purpose in schemas:
    spark.sql(f"CREATE SCHEMA IF NOT EXISTS `{CATALOG}`.`{schema}` COMMENT '{purpose}, for {USER_EMAIL}. Safe to delete.'")
    print(f"Schema ready: {CATALOG}.{schema}")
    show_link(f"  {schema}", catalog_explorer_url(CATALOG, schema))

# COMMAND ----------

# MAGIC %md
# MAGIC ### 1.2 Check your Lakebase project (used from step 2 on)
# MAGIC The app does not need it yet. This only tells you early if something is off.

# COMMAND ----------

try:
    target = lakebase_target(PROJECT_NAME, BRANCH)
    print(f"Found {target['project']} (Postgres {target['pg_version']}), branch {target['branch_id']}")
    if target["pg_version"] and target["pg_version"] < 17:
        print("WARNING: Lakehouse Sync (step 4 with USE_CDF_PIPELINES = True) needs Postgres 17. Create a new project on Postgres 17 and set PROJECT_NAME.")
except Exception as e:
    print(f"Not found yet: {str(e)[:200]}")
    print("That is fine for now. Create the project (by hand, or with 00_optional_lakebase_project_setup) before step 2.")

# COMMAND ----------

# MAGIC %md
# MAGIC ### 1.3 Create the app
# MAGIC A Databricks App gets its own compute and its own **service principal**: an identity the app uses to reach data.
# MAGIC Nothing is attached yet, because PGlite needs no external resources.

# COMMAND ----------

if get_app():
    print(f"App {APP_NAME} already exists, reusing it.")
else:
    api("POST", "/api/2.0/apps", body={"name": APP_NAME, "description": "DataCart storefront (Lakebase data workshop)"})
    print(f"Created app {APP_NAME}. Starting its compute...")
wait_for_app_compute()
show_link("App (manage)", f"{WORKSPACE_HOST}/apps/{APP_NAME}")

# COMMAND ----------

# MAGIC %md
# MAGIC ### 1.4 Deploy it, with PGlite
# MAGIC The source is the `app/` folder next to this notebook. The deployment request carries the environment:
# MAGIC
# MAGIC ```
# MAGIC POST /api/2.0/apps/<your app>/deployments
# MAGIC {"source_code_path": "<this folder>/app", "mode": "SNAPSHOT",
# MAGIC  "env_vars": [{"name": "USE_LAKEBASE", "value": "false"}, {"name": "ANALYTICS_SCHEMA", "value": "<GOLD_SCHEMA>"}]}
# MAGIC ```
# MAGIC The platform installs the Node dependencies, runs `pnpm run build` (server bundle + React client) and starts
# MAGIC `pnpm run start`. With `USE_LAKEBASE=false`, `app/server/db.ts` starts PGlite in-process and loads the seed data.
# MAGIC `ANALYTICS_SCHEMA` is where the app will look for the synced tables in step 4. Until they exist, it hides those features.
# MAGIC
# MAGIC ![Step 1: your browser talks to the DataCart app; inside the app process the React client, the Node server and PGlite, an in-memory Postgres loaded from schema.sql and seed.sql. The service principal has nothing attached, and a restart erases the data](./images/step1_pglite.png)

# COMMAND ----------

deployment = deploy_app(app_env())
app = wait_for_deployment(deployment["deployment_id"])
show_link("DataCart (open)", app.get("url"))

# COMMAND ----------

# MAGIC %md
# MAGIC ### 1.5 Hands on: an app with amnesia
# MAGIC 1. Open the app. The badge in the header says **PGlite · in memory**. You are signed in as yourself: the app
# MAGIC    turns your workspace identity into a shopper.
# MAGIC 2. Add a couple of products to your cart and **Place order**. Your order shows on **Orders**, and the stock went down.
# MAGIC 3. Open a product and **write a review**. Write one you really mean, good or bad: in step 4 an AI function reads it.
# MAGIC 4. Now restart the app: on the app's page (link above) click **Stop**, wait for it to stop, then **Start**.
# MAGIC 5. Reload the app. Your order, your cart and your review are gone. PGlite lives and dies with the app process.
# MAGIC
# MAGIC **Next:** `02_seed_lakebase` (create the project first if you have not: `00_optional_lakebase_project_setup`).
