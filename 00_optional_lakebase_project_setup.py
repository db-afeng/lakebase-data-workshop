# Databricks notebook source
# /// script
# [tool.databricks.environment]
# environment_version = "6"
# ///
# MAGIC %md
# MAGIC # Step 0 (optional): create your Lakebase project
# MAGIC
# MAGIC **Lakebase** is Databricks' serverless Postgres. In this workshop it becomes the database behind the DataCart app,
# MAGIC then the bridge between the app and the lakehouse.
# MAGIC
# MAGIC | Step | Notebook | What happens |
# MAGIC |---|---|---|
# MAGIC | 0 | **create the project by hand** (or this notebook) | A Lakebase project: `production` branch, `databricks_postgres` database, autoscaling compute |
# MAGIC | 1 | `01_workshop_setup` | Unity Catalog schemas for later, and the DataCart app on an in-memory PGlite database |
# MAGIC | 2 | `02_seed_lakebase` | The app's tables in Lakebase, filled with seed data |
# MAGIC | 3 | `03_redeploy_app_with_lakebase` | Redeploy the app with the `USE_LAKEBASE` flag on |
# MAGIC | 4 | `04_lakebase_to_lakehouse` | Lakebase → lakehouse (a Unity Catalog catalog, or a Lakehouse Sync change feed), an SDP pipeline, and synced tables back to the app |
# MAGIC | 5 | `05_ltap_command_centre` | Live analytics on the app's tables with a Real-Time warehouse, and the Command Centre app |
# MAGIC | 6 | `06_ltap_traffic` | Simulated traffic for the Command Centre |
# MAGIC | end | `99_cleanup` | Remove everything the workshop created |
# MAGIC
# MAGIC ![The workshop map: Lakebase project (0), the app on PGlite (1), seeded Lakebase tables (2), the app on Lakebase (3), the lakehouse loop with a pipeline and synced tables (4), live analytics with a Real-Time warehouse (5) and simulated traffic (6), with step 0 highlighted](./images/workshop_step0.png)
# MAGIC
# MAGIC ### Most of the time you create the project by hand
# MAGIC 1. Open **Lakebase** from the app switcher (top right) and click **New project**.
# MAGIC 2. Give it a name, for example `datacart-workshop-<your username>`.
# MAGIC 3. Choose **Postgres 17**. Lakehouse Sync (step 4 with `USE_CDF_PIPELINES = True`) needs it.
# MAGIC 4. Keep the other defaults and create it. You get a `production` branch, a `databricks_postgres` database and a read-write compute.
# MAGIC 5. Open **`workshop_variables`** and set `PROJECT_NAME` to the name you chose.
# MAGIC
# MAGIC Then go to `01_workshop_setup`. **Only run this notebook if you want the project created for you** (it uses
# MAGIC `PROJECT_NAME` from `workshop_variables`, or `datacart-workshop-<your username>` if you left it blank).

# COMMAND ----------

# MAGIC %pip install -q "psycopg[binary]>=3.2"
# MAGIC %restart_python

# COMMAND ----------

# MAGIC %run ./_workshop_config

# COMMAND ----------

# MAGIC %md
# MAGIC ### 0.1 Create the project (or reuse it)
# MAGIC Creating a project also creates its `production` branch, the `databricks_postgres` database and a read-write compute
# MAGIC that autoscales and scales to zero when idle. It takes about a minute. If the project already exists it is reused unchanged.
# MAGIC If it was deleted from the Lakebase UI in the last 7 days, it is restored instead (a deleted project keeps its ID until it is purged).

# COMMAND ----------

project = find_project(PROJECT_NAME)
if project:
    print(f"Reusing {project.name}")
else:
    if not re.fullmatch(r"[a-z][a-z0-9-]{1,61}[a-z0-9]", PROJECT_NAME):
        raise ValueError(f"'{PROJECT_NAME}' is not a valid project ID: 3-63 lowercase letters, digits or hyphens, starting with a letter.")
    try:  # a project deleted from the Lakebase UI keeps its ID for 7 days
        deleted = w.postgres.get_project(name=f"projects/{PROJECT_NAME}")
    except NotFound:
        deleted = None
    if deleted and deleted.delete_time:
        print(f"projects/{PROJECT_NAME} was deleted but is still recoverable. Restoring it, with its data...")
        w.postgres.undelete_project(name=deleted.name).wait()
    else:
        print(f"Creating projects/{PROJECT_NAME} on Postgres 17 (about a minute)...")
        w.postgres.create_project(
            project_id=PROJECT_NAME,
            project=postgres.Project(spec=postgres.ProjectSpec(display_name=PROJECT_NAME, pg_version=17)),
        ).wait()
    print(f"Ready: projects/{PROJECT_NAME}")

target = lakebase_target(PROJECT_NAME, BRANCH)
print(json.dumps({k: target[k] for k in ("project", "pg_version", "branch", "database", "endpoint", "host")}, indent=2))
if target["pg_version"] and target["pg_version"] < 17:
    print(f"WARNING: this project runs Postgres {target['pg_version']}. Lakehouse Sync (step 4) needs Postgres 17: create a new project.")

# COMMAND ----------

# MAGIC %md
# MAGIC ### Done
# MAGIC If you changed nothing in `workshop_variables`, the notebooks find this project by its default name. Otherwise set
# MAGIC `PROJECT_NAME` there. **Next:** `01_workshop_setup`.
