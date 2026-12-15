# Databricks notebook source
# /// script
# [tool.databricks.environment]
# environment_version = "6"
# ///
# MAGIC %md
# MAGIC # Clean up the workshop (~3 min)
# MAGIC
# MAGIC Run this **once, when you have finished**. It removes only what the workshop created, in this order:
# MAGIC
# MAGIC 0. Step 5 (`DELETE_LTAP = True`): the Command Centre app, the `LTAP_SCHEMA` Delta tables and the Real-Time warehouse
# MAGIC    step 5 created (`RT_WAREHOUSE_NAME`). A warehouse you created by hand and set in `RT_WAREHOUSE_ID` is kept.
# MAGIC 1. The two synced tables (and their sync pipelines).
# MAGIC 2. The SDP pipeline `datacart-analytics-<user>`.
# MAGIC 3. The Lakehouse Sync (CDF) configuration on your branch, if you used `USE_CDF_PIPELINES = True`.
# MAGIC 4. The Unity Catalog catalog over your Lakebase database (step 4 with `USE_CDF_PIPELINES = False`, or by hand in step 2).
# MAGIC 5. The DataCart app (`DELETE_APP = True`), or, if you keep it, switches it back to PGlite.
# MAGIC 6. Your Lakebase project, **purged** with every branch and row in it (`DELETE_LAKEBASE_PROJECT = True`). Purged
# MAGIC    projects cannot be recovered. With `False` the project and the app's tables stay; only the synced copies are dropped.
# MAGIC 7. The Unity Catalog schemas `CDF_SCHEMA` and `GOLD_SCHEMA`, with everything in them.
# MAGIC
# MAGIC The flags live in `workshop_variables` (cleanup section). **Action:** check them, then **Run all**.

# COMMAND ----------

# MAGIC %pip install -q "psycopg[binary]>=3.2"
# MAGIC %restart_python

# COMMAND ----------

# MAGIC %run ./_workshop_config

# COMMAND ----------


def attempt(label, fn):
    try:
        fn()
        print(f"Done     {label}")
    except Exception as e:
        msg = str(e)
        gone = isinstance(e, NotFound) or any(s in msg.lower() for s in ("not found", "does not exist", "not_found"))
        print(f"{'Gone     ' if gone else 'FAILED   '}{label}  {'' if gone else msg[:300]}")


project = find_project(PROJECT_NAME)
target = None
if project:
    try:
        target = lakebase_target(PROJECT_NAME, BRANCH)
    except Exception as e:
        print(f"Note: could not read branch {BRANCH} of {project.name}: {str(e)[:200]}")


def delete_synced(table):
    w.postgres.delete_synced_table(name=f"synced_tables/{CATALOG}.{GOLD_SCHEMA}.{table}_synced").wait()


def delete_pipeline():
    found = api("GET", "/api/2.0/pipelines", query={"filter": f"name LIKE '{PIPELINE_NAME}'"}).get("statuses") or []
    if not found:
        raise NotFound(f"pipeline {PIPELINE_NAME} not found")
    for p in found:
        api("DELETE", f"/api/2.0/pipelines/{p['pipeline_id']}")


def delete_cdf_config():
    if not target:
        raise NotFound("no Lakebase branch")
    try:
        configs = api("GET", f"/api/2.0/postgres/{target['database']}/cdf-configs").get("cdf_configs") or []
    except NotFound:
        configs = []
    mine = [c for c in configs if c.get("postgres_schema", (c.get("spec") or {}).get("postgres_schema")) in (PG_SCHEMA, None)]
    if not mine:
        raise NotFound("no CDF config")
    for c in mine:
        api("DELETE", f"/api/2.0/postgres/{c['name']}")


def delete_lakebase_catalog():
    try:
        w.postgres.delete_catalog(name=f"catalogs/{LAKEBASE_CATALOG}").wait()
    except NotFound:
        w.catalogs.delete(LAKEBASE_CATALOG, force=True)  # registered by hand from Catalog Explorer


def delete_app():
    if not get_app():
        raise NotFound(f"app {APP_NAME} not found")
    api("DELETE", f"/api/2.0/apps/{APP_NAME}")


def app_back_to_pglite():
    if not get_app():
        raise NotFound(f"app {APP_NAME} not found")
    set_app_resources([])
    wait_for_app_compute()
    deploy_app(app_env())


def drop_gold_pg_schema():
    with pg_connect(target) as conn:
        conn.execute(f'DROP SCHEMA IF EXISTS "{GOLD_SCHEMA}" CASCADE')


def delete_command_centre():
    if not get_app(COMMAND_CENTRE_APP_NAME):
        raise NotFound(f"app {COMMAND_CENTRE_APP_NAME} not found")
    api("DELETE", f"/api/2.0/apps/{COMMAND_CENTRE_APP_NAME}")


def delete_rt_warehouse():
    found = [wh for wh in w.warehouses.list() if wh.name == RT_WAREHOUSE_NAME]
    if not found:
        raise NotFound(f"warehouse {RT_WAREHOUSE_NAME} not found")
    for wh in found:
        w.warehouses.delete(wh.id)


if DELETE_LTAP:
    attempt(f"app {COMMAND_CENTRE_APP_NAME}", delete_command_centre)
    if RT_WAREHOUSE_ID:
        print(f"Kept     warehouse {RT_WAREHOUSE_ID} (yours, from RT_WAREHOUSE_ID)")
    else:
        attempt(f"warehouse {RT_WAREHOUSE_NAME}", delete_rt_warehouse)
    attempt(f"schema {CATALOG}.{LTAP_SCHEMA}", lambda: spark.sql(f"DROP SCHEMA IF EXISTS `{CATALOG}`.`{LTAP_SCHEMA}` CASCADE"))
for table in (INSIGHTS_TABLE, SENTIMENT_TABLE):
    attempt(f"synced table {CATALOG}.{GOLD_SCHEMA}.{table}_synced", lambda t=table: delete_synced(t))
attempt(f"pipeline {PIPELINE_NAME}", delete_pipeline)
attempt(f"Lakehouse Sync config for {PG_SCHEMA}", delete_cdf_config)
attempt(f"catalog {LAKEBASE_CATALOG}", delete_lakebase_catalog)
if DELETE_APP:
    attempt(f"app {APP_NAME}", delete_app)
else:
    attempt(f"app {APP_NAME} back on PGlite (redeploying, ~3 min)", app_back_to_pglite)
if DELETE_LAKEBASE_PROJECT:
    if project:
        attempt(f"Lakebase project {project.name} (all branches and data)", lambda: w.postgres.delete_project(name=project.name, purge=True).wait())
    else:
        print(f"Gone     Lakebase project {PROJECT_NAME}")
elif target:
    attempt(f"Postgres schema {GOLD_SCHEMA} (synced copies)", drop_gold_pg_schema)
    print(f"Kept     Lakebase project {project.name} (DELETE_LAKEBASE_PROJECT = False)")
for schema in (CDF_SCHEMA, GOLD_SCHEMA):
    attempt(f"schema {CATALOG}.{schema}", lambda s=schema: spark.sql(f"DROP SCHEMA IF EXISTS `{CATALOG}`.`{s}` CASCADE"))

# COMMAND ----------

# MAGIC %md
# MAGIC ### Verify

# COMMAND ----------

left = []
for schema in (CDF_SCHEMA, GOLD_SCHEMA):
    if spark.catalog.databaseExists(f"{CATALOG}.{schema}"):
        left.append(f"schema {CATALOG}.{schema}")
if spark.sql(f"SHOW CATALOGS LIKE '{LAKEBASE_CATALOG}'").count():
    left.append(f"catalog {LAKEBASE_CATALOG}")
if DELETE_LAKEBASE_PROJECT and find_project(PROJECT_NAME):
    left.append(f"Lakebase project {PROJECT_NAME}")
if DELETE_APP and get_app():
    left.append(f"app {APP_NAME}")
if DELETE_LTAP:
    if get_app(COMMAND_CENTRE_APP_NAME):
        left.append(f"app {COMMAND_CENTRE_APP_NAME}")
    if not RT_WAREHOUSE_ID and any(wh.name == RT_WAREHOUSE_NAME for wh in w.warehouses.list()):
        left.append(f"warehouse {RT_WAREHOUSE_NAME}")
    if spark.catalog.databaseExists(f"{CATALOG}.{LTAP_SCHEMA}"):
        left.append(f"schema {CATALOG}.{LTAP_SCHEMA}")
if api("GET", "/api/2.0/pipelines", query={"filter": f"name LIKE '{PIPELINE_NAME}'"}).get("statuses"):
    left.append(f"pipeline {PIPELINE_NAME}")

if left:
    print("Still present (re-run the cleanup cell, or check the messages above):")
    for item in left:
        print(f"  - {item}")
else:
    print("All clean. Nothing from the workshop remains.")
