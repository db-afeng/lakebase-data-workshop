# Databricks notebook source
# /// script
# [tool.databricks.environment]
# environment_version = "6"
# ///
# MAGIC %md
# MAGIC # Preflight check: can you run this workshop here? (~10 min, run it before the day)
# MAGIC
# MAGIC This notebook checks your workspace and permissions for **both tracks** of step 4, and tells you which ones will work:
# MAGIC
# MAGIC | Track | `FREE_EDITION` | How step 4 gets data out of Lakebase |
# MAGIC |---|---|---|
# MAGIC | **Lakehouse Sync** | `False` (default) | Lakehouse Sync streams every change into Delta `lb_<table>_history` tables |
# MAGIC | **Lakebase as a UC catalog** | `True` | The Lakebase database is registered as a Unity Catalog catalog and the pipeline snapshots it |
# MAGIC
# MAGIC It does not just read settings: it **tries everything the workshop does**, on throwaway resources named `wsprobe…`,
# MAGIC and deletes them at the end (even if a check fails):
# MAGIC
# MAGIC | Probe | What it proves |
# MAGIC |---|---|
# MAGIC | Install `psycopg` from PyPI | Serverless can reach PyPI (steps 0, 2, 3, 4) |
# MAGIC | Create a schema and a table in `CATALOG` | You can create the workshop schemas and tables (step 1) |
# MAGIC | Create a Lakebase project on Postgres 17, connect, create a table | Lakebase works for you (steps 0, 2, 3) |
# MAGIC | Read and change the project's permissions | You can give the app's service principal access (step 3) |
# MAGIC | Start a Lakehouse Sync (CDF) and wait for the history table | **Lakehouse Sync track** (step 4) |
# MAGIC | Register the Lakebase database as a UC catalog and query it | **UC catalog track** (step 4), and the optional part of step 2 |
# MAGIC | Run a tiny serverless SDP pipeline | The step 4 pipeline can run |
# MAGIC | `ai_analyze_sentiment` | AI Functions work (step 4) |
# MAGIC | Create a synced table back into Lakebase | Reverse ETL to the app (step 4) |
# MAGIC | Create (no compute) and delete a Databricks App | You can create the DataCart app (step 1) |
# MAGIC
# MAGIC It also checks the resources you will use for real, if they already exist: `CATALOG`, and the Lakebase project and app
# MAGIC under the workshop's default names (`datacart-workshop-<username>`, `datacart-<username>-<4 chars>`).
# MAGIC
# MAGIC This notebook is **self-contained**: import it on its own into any workspace, no repo needed.
# MAGIC
# MAGIC **Action:** set `CATALOG` in the next cell, attach **serverless** compute, then **Run all**. Read the report at the
# MAGIC bottom. Re-running is safe.

# COMMAND ----------

# --- The only setting: the catalog you will use in the workshop (the same value as CATALOG in workshop_variables) -----
CATALOG = ""  # "" = the workspace's default catalog

# COMMAND ----------

import hashlib
import io
import json
import os
import re
import subprocess
import sys
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor

from databricks.sdk import WorkspaceClient
from databricks.sdk.errors import NotFound
from databricks.sdk.service.workspace import ImportFormat

try:
    from databricks.sdk.service import postgres
except ImportError as e:
    raise ImportError(
        "This notebook needs serverless environment version 6 or later: open the Environment side panel and pick it. "
        "Older environments ship a Databricks SDK without the Lakebase API."
    ) from e

# ---- Who you are, and the names the workshop derives from your username (same rules as the workshop notebooks) ----
w = WorkspaceClient()
USER_EMAIL = w.current_user.me().user_name
_local = USER_EMAIL.split("@", 1)[0].lower()
USER_SLUG = re.sub(r"[^a-z0-9]+", "_", _local).strip("_")
USER_DASH = re.sub(r"[^a-z0-9-]+", "-", _local).strip("-")
_HASH4 = hashlib.sha1(USER_EMAIL.lower().encode()).hexdigest()[:4]

CATALOG = CATALOG.strip() or spark.sql("SELECT current_catalog()").first()[0]
# The workshop's default names for your Lakebase project and app (checked in section 3 if they already exist)
PROJECT_NAME = f"datacart-workshop-{USER_DASH}"[:63].rstrip("-")
APP_NAME = f"datacart-{USER_DASH[:14].strip('-')}-{_HASH4}"
CDF_SCHEMA = f"datacart_cdf_{USER_SLUG}"
GOLD_SCHEMA = f"datacart_gold_{USER_SLUG}"
LAKEBASE_CATALOG = f"datacart_pg_{USER_SLUG}"
BRANCH = "production"
PG_DATABASE = "databricks_postgres"
PG_SCHEMA = "ecommerce"

# ---- Small helpers ----


def api(method, path, body=None, query=None):
    return w.api_client.do(method, path, body=body, query=query) or {}


_NOT_READY = ("not ready", "provisioning", "being created", "in progress", "try again", "temporarily unavailable",
              "timed out", "timeout", "connection reset", "bad gateway", "does not exist")


def retry_until_ready(fn, what="resource", timeout_s=600, poll_s=15, retry_if=None):
    """Call fn() until it stops failing with a 'not ready yet' error."""
    retry_if = retry_if or (lambda e: any(s in str(e).lower() for s in _NOT_READY))
    start = time.time()
    while True:
        try:
            return fn()
        except Exception as e:
            if not retry_if(e) or time.time() - start > timeout_s:
                raise
            time.sleep(poll_s)


def get_app(name):
    try:
        return api("GET", f"/api/2.0/apps/{name}")
    except NotFound:
        return None


def find_project(name):
    """Accepts a project ID, projects/<id>, the display name from the Lakebase UI, or the project UUID."""
    key = name.strip().removeprefix("projects/")
    if re.fullmatch(r"[a-z][a-z0-9-]{0,62}", key):
        try:
            project = w.postgres.get_project(name=f"projects/{key}")
            if not project.delete_time:
                return project
        except NotFound:
            pass
    for project in w.postgres.list_projects():
        names = {project.name.removeprefix("projects/"), project.uid,
                 project.status.display_name if project.status else None,
                 project.spec.display_name if project.spec else None}
        if key in names:
            return project
    return None


def lakebase_target(project_name, branch="production"):
    """Resource paths, Postgres version and endpoint host of a project's branch."""
    project = find_project(project_name)
    if project is None:
        raise RuntimeError(f"No Lakebase project called '{project_name}'.")
    branch_path = f"{project.name}/branches/{branch}"
    w.postgres.get_branch(name=branch_path)
    databases = [d for d in w.postgres.list_databases(parent=branch_path) if d.status and d.status.postgres_database == PG_DATABASE]
    if not databases:
        raise RuntimeError(f"Database {PG_DATABASE} not found on {branch_path}.")
    rw = postgres.EndpointType.ENDPOINT_TYPE_READ_WRITE
    endpoints = [e for e in w.postgres.list_endpoints(parent=branch_path)
                 if ((e.status.endpoint_type if e.status else None) or (e.spec.endpoint_type if e.spec else None)) == rw]
    if not endpoints:
        raise RuntimeError(f"{branch_path} has no read-write compute yet.")
    endpoint = w.postgres.get_endpoint(name=endpoints[0].name)
    host = endpoint.status.hosts.host if endpoint.status and endpoint.status.hosts else None
    if not host:
        raise RuntimeError(f"{endpoint.name} has no hostname yet.")
    return {"project": project.name, "project_id": project.name.removeprefix("projects/"),
            "pg_version": project.status.pg_version if project.status else None, "branch": branch_path,
            "database": databases[0].name, "endpoint": endpoint.name, "host": host}


def pg_connect(target, attempts=5):
    """Connect as you, with a short-lived OAuth token as the password. Retries while the compute wakes up."""
    import psycopg

    for attempt in range(attempts):
        token = w.postgres.generate_database_credential(endpoint=target["endpoint"]).token
        try:
            return psycopg.connect(host=target["host"], port=5432, dbname=PG_DATABASE, user=USER_EMAIL, password=token,
                                   sslmode="require", connect_timeout=20, autocommit=True)
        except psycopg.OperationalError:
            if attempt == attempts - 1:
                raise
            time.sleep(2**attempt)


# ---- Recording results ----
PASS, WARN, FAIL, SKIP, NA = "PASS", "WARN", "FAIL", "SKIP", "-"
RESULTS = []
_lock = threading.Lock()
_t0 = time.time()


def log(msg):
    with _lock:
        print(f"[{int(time.time() - _t0):>4}s] {msg}", flush=True)


def record(area, check, sync, uccat, detail="", fix=""):
    """sync / uccat: the status of this check for the Lakehouse Sync track and the UC catalog track (NA = not needed)."""
    with _lock:
        RESULTS.append({"area": area, "check": check, "sync": sync, "uccat": uccat, "detail": str(detail)[:400], "fix": fix})
    worst = FAIL if FAIL in (sync, uccat) else WARN if WARN in (sync, uccat) else SKIP if SKIP in (sync, uccat) else PASS
    log(f"{worst:<4} {area} / {check}" + (f": {str(detail)[:200]}" if detail and worst != PASS else ""))


def both(status):
    return status, status


def err(e):
    return f"{type(e).__name__}: {str(e).splitlines()[0] if str(e) else ''}"[:400]


def hint(e, default=""):
    """Turn a known error message into a fix."""
    m = str(e).lower()
    if "default storage" in m:
        return ("CATALOG uses default storage, which Lakehouse Sync does not support. Use a catalog with its own managed "
                "location (an external location), or set FREE_EDITION = True for the UC catalog track.")
    if "private endpoint" in m or "privatelink" in m or "private link" in m:
        return "The catalog's storage is only reachable through a private endpoint. Use a catalog on publicly reachable storage."
    if "preview" in m or "not enabled" in m or "feature_disabled" in m or "not supported in this workspace" in m:
        return "This feature is not enabled in the workspace. Ask a workspace admin to turn on the preview (Settings > Previews)."
    if "quota" in m or "limit" in m and "exceed" in m:
        return "A workspace limit was reached. Ask an admin to free up or raise the quota."
    if "permission" in m or "not authorized" in m or "forbidden" in m or "does not have" in m or "403" in m:
        return default or "You are missing a permission for this. Ask a workspace admin (see the detail column)."
    return default


# Fixed probe names per user: a re-run finds and deletes whatever an interrupted earlier run left behind.
PROBE_PROJECT = f"wsprobe-{USER_DASH[:40].strip('-')}"
PROBE_PIPELINE = f"{PROBE_PROJECT}-pipeline"
PROBE_APP = f"wsprobe-{USER_DASH[:12].strip('-')}-{_HASH4}"  # app names are at most 30 characters
PROBE_SLUG = f"wsprobe_{USER_SLUG[:40]}"
PROBE_LB_CATALOG = f"{PROBE_SLUG}_pg"
PROBE_TABLE = "wsprobe_source"  # Delta table, source of the probe synced table wsprobe_source_synced
PROBE_PG_SCHEMA = "wsprobe"
PROBE_PG_TABLE = "wsprobe_items"  # Lakehouse Sync names its history table lb_wsprobe_items_history
PROBE_FILES = f"/Workspace/Users/{USER_EMAIL}/.workshop_preflight"
print(f"Checking for {USER_EMAIL}")
print(f"  CATALOG      : {CATALOG}")
print(f"  Lakebase     : {PROJECT_NAME}")
print(f"  App          : {APP_NAME}")
print(f"Probe resources (all deleted at the end): project {PROBE_PROJECT}, schema {CATALOG}.{PROBE_SLUG}, "
      f"catalog {PROBE_LB_CATALOG}, pipeline {PROBE_PIPELINE}, app {PROBE_APP}")

# COMMAND ----------

# MAGIC %md
# MAGIC ### Clear leftovers from an earlier run
# MAGIC Each run deletes its probes at the end. If a run was interrupted before that, its `wsprobe…` resources stay
# MAGIC behind: this cell deletes all of them first. (Do not run two copies of this notebook at the same time.)

# COMMAND ----------

PROBE_SCHEMA = None  # where probe tables go (a throwaway schema, or GOLD_SCHEMA if you cannot create schemas)
CDF_PROBE_SCHEMA = None  # where the Lakehouse Sync probe writes its history table
CREATED_PROBE_SCHEMA = False


def wait_postgres_operation(op, timeout_s=900, poll_s=10):
    start = time.time()
    while not op.get("done"):
        if time.time() - start > timeout_s:
            raise TimeoutError(f"Operation {op.get('name')} did not finish in {timeout_s}s")
        time.sleep(poll_s)
        op = api("GET", f"/api/2.0/postgres/{op['name']}")
    if op.get("error"):
        raise RuntimeError(op["error"].get("message") or op["error"])
    return op.get("response") or {}


def delete_synced(full_name):
    try:
        w.postgres.delete_synced_table(name=f"synced_tables/{full_name}").wait()
    except NotFound:
        pass


def delete_lakebase_catalog(name):
    try:
        w.postgres.delete_catalog(name=f"catalogs/{name}").wait()
    except NotFound:
        if spark.sql(f"SHOW CATALOGS LIKE '{name}'").count():
            w.catalogs.delete(name, force=True)


def delete_project(name):
    project = find_project(name)
    if project:
        w.postgres.delete_project(name=project.name, purge=True).wait()
    else:  # a soft-deleted probe from an interrupted run still holds the ID: purge it
        try:
            p = w.postgres.get_project(name=f"projects/{name}")
            if p.delete_time:
                w.postgres.delete_project(name=p.name, purge=True).wait()
        except NotFound:
            pass


def delete_app(name):
    try:
        api("DELETE", f"/api/2.0/apps/{name}")
    except NotFound:
        pass


def delete_pipelines(name):
    for p in api("GET", "/api/2.0/pipelines", query={"filter": f"name LIKE '{name}'"}).get("statuses") or []:
        api("DELETE", f"/api/2.0/pipelines/{p['pipeline_id']}")


def delete_probe_cdf_configs(target):
    try:
        configs = api("GET", f"/api/2.0/postgres/{target['database']}/cdf-configs").get("cdf_configs") or []
    except NotFound:
        configs = []
    for c in configs:
        if c.get("postgres_schema", (c.get("spec") or {}).get("postgres_schema")) == PROBE_PG_SCHEMA:
            api("DELETE", f"/api/2.0/postgres/{c['name']}")


def attempt_all(steps, quiet=False):
    leftovers = []
    for label, fn in steps:
        try:
            fn()
        except NotFound:
            pass
        except Exception as e:
            if "not found" not in str(e).lower() and "does not exist" not in str(e).lower():
                leftovers.append(f"{label}: {err(e)}")
    if not quiet:
        for item in leftovers:
            print(f"Could not delete {item}")
    return leftovers


def cleanup_probes(probe_target=None):
    """Delete this run's probes."""
    steps = []
    if CATALOG and PROBE_SCHEMA:
        steps.append(("probe synced table", lambda: delete_synced(f"{CATALOG}.{PROBE_SCHEMA}.{PROBE_TABLE}_synced")))
    steps += [("probe pipeline", lambda: delete_pipelines(PROBE_PIPELINE)),
              ("probe Lakebase catalog", lambda: delete_lakebase_catalog(PROBE_LB_CATALOG)),
              ("probe app", lambda: delete_app(PROBE_APP))]
    if probe_target and probe_target["project"] != f"projects/{PROBE_PROJECT}":  # probes ran on your real project
        steps.append(("probe Lakehouse Sync config", lambda: delete_probe_cdf_configs(probe_target)))

        def drop_pg_objects():
            with pg_connect(probe_target) as conn:
                conn.execute(f'DROP SCHEMA IF EXISTS "{PROBE_PG_SCHEMA}" CASCADE')
                if PROBE_SCHEMA:
                    conn.execute(f'DROP TABLE IF EXISTS "{PROBE_SCHEMA}".{PROBE_TABLE}_synced')
        steps.append(("probe Postgres schema", drop_pg_objects))
    steps.append(("probe Lakebase project", lambda: delete_project(PROBE_PROJECT)))
    if CATALOG and CREATED_PROBE_SCHEMA:
        steps.append(("probe UC schema", lambda: spark.sql(f"DROP SCHEMA IF EXISTS `{CATALOG}`.`{PROBE_SLUG}` CASCADE")))
    elif CATALOG and PROBE_SCHEMA:
        def drop_tables():
            spark.sql(f"DROP TABLE IF EXISTS `{CATALOG}`.`{PROBE_SCHEMA}`.{PROBE_TABLE}")
            if CDF_PROBE_SCHEMA:
                spark.sql(f"DROP TABLE IF EXISTS `{CATALOG}`.`{CDF_PROBE_SCHEMA}`.lb_{PROBE_PG_TABLE}_history")
        steps.append(("probe UC tables", drop_tables))
    steps.append(("probe files", lambda: w.workspace.delete(PROBE_FILES.removeprefix("/Workspace"), recursive=True)))
    return attempt_all(steps)


def cleanup_all_probes():
    """Delete every probe an earlier run could have left: the probe schema (and the synced table in it), probe tables in
    your workshop schemas, the probe catalog, project, pipeline, app and files."""
    steps = [("probe synced table", lambda: [delete_synced(f"{CATALOG}.{s}.{PROBE_TABLE}_synced") for s in (PROBE_SLUG, GOLD_SCHEMA)]),
             ("probe pipeline", lambda: delete_pipelines(PROBE_PIPELINE)),
             ("probe Lakebase catalog", lambda: delete_lakebase_catalog(PROBE_LB_CATALOG)),
             ("probe app", lambda: delete_app(PROBE_APP))]
    existing = find_project(PROJECT_NAME)
    if existing:  # probes may have run on your real project, if you could not create one
        try:
            steps.append(("probe Lakehouse Sync config", lambda: delete_probe_cdf_configs(lakebase_target(PROJECT_NAME, BRANCH))))
        except Exception:
            pass
    steps.append(("probe Lakebase project", lambda: delete_project(PROBE_PROJECT)))

    def drop_uc():
        spark.sql(f"DROP SCHEMA IF EXISTS `{CATALOG}`.`{PROBE_SLUG}` CASCADE")
        for schema, table in ((GOLD_SCHEMA, PROBE_TABLE), (CDF_SCHEMA, f"lb_{PROBE_PG_TABLE}_history")):
            if spark.catalog.databaseExists(f"{CATALOG}.{schema}"):
                spark.sql(f"DROP TABLE IF EXISTS `{CATALOG}`.`{schema}`.{table}")
    steps.append(("probe UC schema and tables", drop_uc))
    steps.append(("probe files", lambda: w.workspace.delete(PROBE_FILES.removeprefix("/Workspace"), recursive=True)))
    return attempt_all(steps, quiet=True)


cleanup_all_probes()
print("Cleared any probes left by an earlier run.")

# COMMAND ----------

# MAGIC %md
# MAGIC ### 1. Compute and environment

# COMMAND ----------

from databricks.sdk.version import __version__ as SDK_VERSION

if os.environ.get("IS_SERVERLESS", "").upper() == "TRUE":
    record("Compute", "Serverless notebook compute", *both(PASS), "Attached to serverless")
else:
    record("Compute", "Serverless notebook compute", *both(WARN), "This notebook does not look like it runs on serverless",
           "The workshop notebooks are written for serverless (environment version 6+). Attach serverless and re-run.")
record("Compute", "Databricks SDK with the Lakebase API", *both(PASS), f"databricks-sdk {SDK_VERSION}")

pip = subprocess.run([sys.executable, "-m", "pip", "install", "-q", "psycopg[binary]>=3.2"], capture_output=True, text=True)
try:
    import psycopg  # noqa: F401

    record("Compute", "Install psycopg from PyPI", *both(PASS), f"psycopg {psycopg.__version__}")
    HAVE_PSYCOPG = True
except ImportError:
    HAVE_PSYCOPG = False
    record("Compute", "Install psycopg from PyPI", *both(FAIL), (pip.stderr or pip.stdout)[-400:],
           "Serverless cannot install packages from PyPI. Ask an admin to allow PyPI (serverless network policy) or "
           "configure a PyPI mirror for the workspace.")


# COMMAND ----------

# MAGIC %md
# MAGIC ### 2. Unity Catalog: your catalog, schemas and storage

# COMMAND ----------

UC_OK = False  # can we write probe tables somewhere in CATALOG


def candidate_catalogs():
    names = []
    try:
        for c in w.catalogs.list():
            if c.catalog_type and c.catalog_type.value in ("MANAGED_CATALOG",) and c.name not in ("system", "samples"):
                names.append(c.name)
    except Exception:
        pass
    return names[:15]


def storage_root_of(catalog):
    info = w.catalogs.get(catalog)
    root = info.storage_root or info.storage_location
    source = "catalog"
    if not root:
        try:
            root, source = w.metastores.summary().storage_root, "metastore"
        except Exception:
            root, source = None, "unknown"
    return info, root, source


if CATALOG in ("hive_metastore", "spark_catalog"):
    record("Unity Catalog", "CATALOG is a Unity Catalog catalog", *both(FAIL), f"CATALOG = {CATALOG} (the default catalog)",
           f"Set CATALOG in the settings cell to a Unity Catalog catalog. Catalogs you can see: {candidate_catalogs()}")
else:
    try:
        info, root, source = storage_root_of(CATALOG)
        spark.sql(f"USE CATALOG `{CATALOG}`")
        record("Unity Catalog", f"Catalog {CATALOG} exists and you can use it", *both(PASS),
               f"type {info.catalog_type.value if info.catalog_type else '?'}, owner {info.owner}")

        # Default storage: Lakehouse Sync cannot write to it. The Lakehouse Sync probe in section 4 is the real test.
        if not root or "dbstorage" in root or "__default_storage" in root:
            record("Unity Catalog", "Catalog storage is not default storage", WARN, NA,
                   f"Storage root ({source}): {root or 'none'}. This looks like Databricks default storage",
                   "Lakehouse Sync does not support catalogs on default storage. Section 4 confirms it. If it fails, use a catalog "
                   "with its own managed location, or the UC catalog track (FREE_EDITION = True).")
        else:
            record("Unity Catalog", "Catalog storage is not default storage", PASS, NA, f"Storage root ({source}): {root}")

        # Can you create schemas (step 1 creates CDF_SCHEMA and GOLD_SCHEMA)?
        try:
            spark.sql(f"CREATE SCHEMA IF NOT EXISTS `{CATALOG}`.`{PROBE_SLUG}` COMMENT 'Workshop preflight probe. Safe to delete.'")
            CREATED_PROBE_SCHEMA = True
            PROBE_SCHEMA = CDF_PROBE_SCHEMA = PROBE_SLUG
            record("Unity Catalog", f"CREATE SCHEMA in {CATALOG}", *both(PASS), "Created a probe schema")
        except Exception as e:
            existing = {s: spark.catalog.databaseExists(f"{CATALOG}.{s}") for s in (CDF_SCHEMA, GOLD_SCHEMA)}
            if existing[GOLD_SCHEMA]:
                PROBE_SCHEMA = GOLD_SCHEMA
                CDF_PROBE_SCHEMA = CDF_SCHEMA if existing[CDF_SCHEMA] else None  # None: the Lakehouse Sync probe is skipped
                record("Unity Catalog", f"CREATE SCHEMA in {CATALOG}", *both(WARN), err(e),
                       f"You cannot create schemas, but {CDF_SCHEMA} / {GOLD_SCHEMA} already exist, so step 1 can reuse them. "
                       "The probes write into them.")
            else:
                record("Unity Catalog", f"CREATE SCHEMA in {CATALOG}", *both(FAIL), err(e),
                       f"Ask the catalog owner for USE CATALOG + CREATE SCHEMA on {CATALOG}, or to create the schemas "
                       f"{CDF_SCHEMA} and {GOLD_SCHEMA} for you and give you ALL PRIVILEGES on them.")

        if PROBE_SCHEMA:
            try:
                t = f"`{CATALOG}`.`{PROBE_SCHEMA}`.{PROBE_TABLE}"
                spark.sql(f"CREATE OR REPLACE TABLE {t} AS SELECT 1 AS id, 'hello from the preflight check' AS note")
                spark.sql(f"SELECT count(*) FROM {t}").collect()
                UC_OK = True
                record("Unity Catalog", f"Create and read a Delta table in {CATALOG}.{PROBE_SCHEMA}", *both(PASS))
            except Exception as e:
                record("Unity Catalog", f"Create and read a Delta table in {CATALOG}.{PROBE_SCHEMA}", *both(FAIL), err(e),
                       hint(e, f"You need USE SCHEMA, CREATE TABLE and SELECT on {CATALOG}.{PROBE_SCHEMA}."))
    except Exception as e:
        record("Unity Catalog", f"Catalog {CATALOG} exists and you can use it", *both(FAIL), err(e),
               f"Check the name, or ask for USE CATALOG on it. Catalogs you can see: {candidate_catalogs()}")

# COMMAND ----------

# MAGIC %md
# MAGIC ### 3. Your real resources, if they already exist
# MAGIC Nothing here is created or changed. If they do not exist yet, that is fine: the workshop creates them.

# COMMAND ----------

# Lakebase project (PROJECT_NAME)
EXISTING_TARGET = None
try:
    if find_project(PROJECT_NAME) is None:
        record("Your resources", f"Lakebase project {PROJECT_NAME}", *both(PASS), "Not created yet (step 0 or the UI creates it)")
    else:
        EXISTING_TARGET = lakebase_target(PROJECT_NAME, BRANCH)
        v = EXISTING_TARGET["pg_version"]
        record("Your resources", f"Lakebase project {PROJECT_NAME} runs Postgres 17", PASS if (v or 17) >= 17 else FAIL, PASS,
               f"Postgres {v}", "" if (v or 17) >= 17 else "Lakehouse Sync in this workshop needs Postgres 17: create a new project on 17.")
        try:
            api("GET", f"/api/2.0/permissions/database-projects/{EXISTING_TARGET['project_id']}")
            record("Your resources", f"CAN MANAGE on {PROJECT_NAME}", *both(PASS))
        except Exception as e:
            record("Your resources", f"CAN MANAGE on {PROJECT_NAME}", *both(FAIL), err(e),
                   "Step 3 grants the app access and Lakehouse Sync needs CAN MANAGE. Ask the project owner for CAN MANAGE.")
        if HAVE_PSYCOPG:
            try:
                with pg_connect(EXISTING_TARGET) as conn:
                    can_create = conn.execute("SELECT has_database_privilege(current_user, current_database(), 'CREATE')").fetchone()[0]
                    owner = conn.execute("SELECT pg_get_userbyid(nspowner) FROM pg_namespace WHERE nspname = %s", (PG_SCHEMA,)).fetchone()
                ok = can_create and (owner is None or owner[0] == USER_EMAIL)
                record("Your resources", f"Postgres: you can create and own schema {PG_SCHEMA}", *both(PASS if ok else FAIL),
                       f"CREATE on {PG_DATABASE}: {can_create}; {PG_SCHEMA} owner: {owner[0] if owner else '(not created yet)'}",
                       "" if ok else f"Step 2 creates {PG_SCHEMA} as you and step 3 grants on it. You need CREATE on {PG_DATABASE} "
                       f"(e.g. the databricks_superuser role) and {PG_SCHEMA} must not belong to someone else.")
            except Exception as e:
                record("Your resources", f"Postgres: connect to {PROJECT_NAME}", *both(FAIL), err(e),
                       "You need a Postgres role on the project. Project owners have one; otherwise ask the owner to add you "
                       "(Lakebase > project > Roles) with databricks_superuser.")
except Exception as e:
    record("Your resources", f"Lakebase project {PROJECT_NAME}", *both(FAIL), err(e), hint(e))

# Databricks App (APP_NAME)
try:
    app = get_app(APP_NAME)
    record("Your resources", f"App {APP_NAME}", *both(PASS), "Not created yet (step 1 creates it)" if not app else
           f"Exists, you can read it (state {(app.get('app_status') or {}).get('state')})")
except Exception as e:
    record("Your resources", f"App {APP_NAME}", *both(FAIL), err(e),
           "An app with this name exists and you cannot manage it. Set a different APP_NAME in workshop_variables.")

# The UC catalog over Lakebase (LAKEBASE_CATALOG)
try:
    if spark.sql(f"SHOW CATALOGS LIKE '{LAKEBASE_CATALOG}'").count():
        owner = w.catalogs.get(LAKEBASE_CATALOG).owner
        record("Your resources", f"Catalog {LAKEBASE_CATALOG}", NA, PASS if owner == USER_EMAIL else WARN, f"Exists, owner {owner}",
               "" if owner == USER_EMAIL else "Step 4 reuses this catalog. Make sure it points at your Lakebase database.")
    else:
        record("Your resources", f"Catalog {LAKEBASE_CATALOG}", NA, PASS, "Not created yet (step 4 creates it)")
except Exception as e:
    record("Your resources", f"Catalog {LAKEBASE_CATALOG}", NA, WARN, err(e))

# COMMAND ----------

# MAGIC %md
# MAGIC ### 4. The probes
# MAGIC They run in parallel. The longest are the Lakehouse Sync snapshot, the synced table and the pipeline (a few minutes each).

# COMMAND ----------

PROBE_TARGET = None


def probe_lakebase():
    """Create a throwaway Postgres 17 project, connect, and make a table the other probes use."""
    global PROBE_TARGET
    try:
        log(f"Creating probe Lakebase project {PROBE_PROJECT} (Postgres 17, ~1 min)...")
        w.postgres.create_project(project_id=PROBE_PROJECT, project=postgres.Project(
            spec=postgres.ProjectSpec(display_name=PROBE_PROJECT, pg_version=17))).wait()
        PROBE_TARGET = retry_until_ready(lambda: lakebase_target(PROBE_PROJECT, "production"), "probe project", timeout_s=300)
        record("Lakebase", "Create a Lakebase project on Postgres 17", *both(PASS), f"{PROBE_TARGET['project']}")
    except Exception as e:
        fix = hint(e, "You cannot create Lakebase projects. Ask an admin for permission, or to create your project "
                      f"({PROJECT_NAME}, Postgres 17) and give you CAN MANAGE on it.")
        if EXISTING_TARGET:
            record("Lakebase", "Create a Lakebase project on Postgres 17", *both(WARN), err(e),
                   f"{fix} Your project {PROJECT_NAME} already exists, so the probes use it (in a throwaway schema).")
            PROBE_TARGET = EXISTING_TARGET
        else:
            record("Lakebase", "Create a Lakebase project on Postgres 17", *both(FAIL), err(e), fix)
            return
    if not HAVE_PSYCOPG:
        record("Lakebase", "Connect to Postgres with an OAuth token", *both(SKIP), "psycopg is not installed")
        PROBE_TARGET = None
        return
    try:
        with pg_connect(PROBE_TARGET) as conn:
            conn.execute(f'CREATE SCHEMA IF NOT EXISTS "{PROBE_PG_SCHEMA}"')
            conn.execute(f'CREATE TABLE IF NOT EXISTS "{PROBE_PG_SCHEMA}".{PROBE_PG_TABLE} (id INT PRIMARY KEY, note TEXT)')
            conn.execute(f'INSERT INTO "{PROBE_PG_SCHEMA}".{PROBE_PG_TABLE} VALUES (1, %s) ON CONFLICT DO NOTHING', ("hello",))
            conn.execute(f'ALTER TABLE "{PROBE_PG_SCHEMA}".{PROBE_PG_TABLE} REPLICA IDENTITY FULL')
        record("Lakebase", "Connect with an OAuth token, create a table, REPLICA IDENTITY FULL", *both(PASS))
    except Exception as e:
        record("Lakebase", "Connect with an OAuth token, create a table, REPLICA IDENTITY FULL", *both(FAIL), err(e),
               "Serverless could not reach the Lakebase endpoint, or your Postgres role cannot create tables. "
               "Check serverless network policies (port 5432 to Lakebase) and your Postgres role.")
        PROBE_TARGET = None
        return
    try:  # step 3: PATCH the project ACL to give the app's service principal CAN_USE
        acl = api("GET", f"/api/2.0/permissions/database-projects/{PROBE_TARGET['project_id']}")
        api("PATCH", f"/api/2.0/permissions/database-projects/{PROBE_TARGET['project_id']}",
            body={"access_control_list": [{"user_name": USER_EMAIL, "permission_level": "CAN_MANAGE"}]})
        record("Lakebase", "Read and change project permissions (step 3)", *both(PASS), f"{len(acl.get('access_control_list') or [])} ACL entries")
    except Exception as e:
        record("Lakebase", "Read and change project permissions (step 3)", *both(FAIL), err(e),
               "Step 3 gives the app's service principal CAN_USE on your project. You need CAN MANAGE on the project.")


def probe_lakehouse_sync():
    """Lakehouse Sync track: start a CDF config on the probe schema and wait for lb_<table>_history in Unity Catalog."""
    check = "Lakehouse Sync: change feed into a Delta history table"
    if not (PROBE_TARGET and UC_OK and CDF_PROBE_SCHEMA):
        why = "no Lakebase project" if not PROBE_TARGET else f"no writable schema in {CATALOG}"
        record("Lakehouse Sync", check, SKIP, NA, f"Skipped: {why} (see above)")
        return
    history = f"{CATALOG}.{CDF_PROBE_SCHEMA}.lb_{PROBE_PG_TABLE}_history"
    try:
        log(f"Starting a probe Lakehouse Sync into {CATALOG}.{CDF_PROBE_SCHEMA}...")
        op = api("POST", f"/api/2.0/postgres/{PROBE_TARGET['database']}/cdf-configs", query={"cdf_config_id": "wsprobe"},
                 body={"catalog": CATALOG, "schema": CDF_PROBE_SCHEMA, "postgres_schema": PROBE_PG_SCHEMA})
        wait_postgres_operation(op)
        start = time.time()
        while time.time() - start < 900:
            if spark.catalog.tableExists(history) and spark.table(history).count() > 0:
                record("Lakehouse Sync", check, PASS, NA, f"{history} has rows after {int(time.time() - start)}s")
                return
            try:  # surface a failed sync early instead of waiting for the timeout
                statuses = api("GET", f"/api/2.0/postgres/{PROBE_TARGET['database']}/cdf-statuses").get("cdf_statuses") or []
                bad = [s for s in statuses if "FAIL" in json.dumps(s).upper() or "ERROR" in json.dumps(s).upper()]
                if bad:
                    raise RuntimeError(json.dumps(bad)[:400])
            except NotFound:
                pass
            time.sleep(20)
        raise TimeoutError(f"{history} did not appear within 15 minutes")
    except Exception as e:
        record("Lakehouse Sync", check, FAIL, NA, err(e),
               hint(e, "Lakehouse Sync needs: the Lakebase Change Data Feed preview enabled by a workspace admin, CAN MANAGE "
                       f"on the project, USE CATALOG + USE SCHEMA + CREATE TABLE on {CATALOG}.{CDF_PROBE_SCHEMA}, and a catalog "
                       "that is not on default storage. Otherwise use the UC catalog track (FREE_EDITION = True)."))


def probe_lakebase_catalog():
    """UC catalog track (and optional step 2): register the database as a catalog and query it from serverless."""
    check = "Register Lakebase as a UC catalog (CREATE CATALOG) and query it"
    if not PROBE_TARGET:
        record("UC catalog", check, SKIP, SKIP, "Skipped: no Lakebase project (see above)")
        return
    try:
        w.postgres.create_catalog(catalog_id=PROBE_LB_CATALOG, catalog=postgres.Catalog(spec=postgres.CatalogCatalogSpec(
            branch=PROBE_TARGET["branch"], postgres_database=PG_DATABASE))).wait()
        n = retry_until_ready(lambda: spark.sql(f"SELECT count(*) AS n FROM `{PROBE_LB_CATALOG}`.`{PROBE_PG_SCHEMA}`.{PROBE_PG_TABLE}").first().n,
                              "probe Lakebase catalog", timeout_s=300, retry_if=lambda e: "not found" in str(e).lower() or
                              "does not exist" in str(e).lower() or "cannot be found" in str(e).lower())
        record("UC catalog", check, PASS, PASS, f"{n} row(s) read live from Postgres through {PROBE_LB_CATALOG}")
    except Exception as e:
        record("UC catalog", check, WARN, FAIL, err(e),
               hint(e, "You need CREATE CATALOG on the metastore (ask a metastore admin), and serverless compute to query it. "
                       "Lakehouse Sync track: only the optional part of step 2 needs this."))


def probe_synced_table():
    """Step 4.4: sync a Delta table into the probe Lakebase project (snapshot mode, like the workshop)."""
    check = "Synced table: Delta -> Lakebase (snapshot)"
    if not (PROBE_TARGET and UC_OK):
        record("Pipeline & sync", check, SKIP, SKIP, "Skipped: needs a Lakebase project and a writable schema (see above)")
        return
    source = f"{CATALOG}.{PROBE_SCHEMA}.{PROBE_TABLE}"
    try:
        log("Creating a probe synced table (a few minutes)...")
        retry_until_ready(  # a brand-new branch sometimes answers "please try again later" for a minute
            lambda: w.postgres.create_synced_table(synced_table_id=f"{source}_synced", synced_table=postgres.SyncedTable(
                spec=postgres.SyncedTableSyncedTableSpec(
                    source_table_full_name=source, primary_key_columns=["id"],
                    scheduling_policy=postgres.SyncedTableSyncedTableSpecSyncedTableSchedulingPolicy.SNAPSHOT,
                    branch=PROBE_TARGET["branch"], postgres_database=PG_DATABASE, create_database_objects_if_missing=True,
                    new_pipeline_spec=postgres.NewPipelineSpec(storage_catalog=CATALOG, storage_schema=PROBE_SCHEMA)))).wait(),
            "synced table", timeout_s=240, poll_s=30,
            retry_if=lambda e: "try again" in str(e).lower() or "internal" in type(e).__name__.lower())
        start = time.time()
        while time.time() - start < 1200:
            status = w.postgres.get_synced_table(name=f"synced_tables/{source}_synced").status
            state = status.detailed_state.value if status and status.detailed_state else "PENDING"
            if "FAILED" in state:
                raise RuntimeError(f"{state}: {status.message}")
            if state.startswith("SYNCED_TABLE_ONLINE") and status.last_sync:
                with pg_connect(PROBE_TARGET) as conn:
                    n = conn.execute(f'SELECT count(*) FROM "{PROBE_SCHEMA}".{PROBE_TABLE}_synced').fetchone()[0]
                record("Pipeline & sync", check, *both(PASS), f"{n} row(s) in Postgres after {int(time.time() - start)}s")
                return
            time.sleep(20)
        raise TimeoutError("The synced table was not online after 20 minutes")
    except Exception as e:
        record("Pipeline & sync", check, *both(FAIL), err(e),
               hint(e, f"Synced tables need USE SCHEMA + CREATE TABLE on {CATALOG}.{PROBE_SCHEMA} (destination and pipeline "
                       "storage), SELECT on the source, and serverless pipelines."))


def probe_pipeline():
    """Step 4.2: create and run a one-dataset serverless SDP pipeline."""
    check = "Serverless SDP pipeline: create and run"
    if not UC_OK:
        record("Pipeline & sync", check, SKIP, SKIP, f"Skipped: no writable schema in {CATALOG}")
        return
    pipeline_id = None
    try:
        path = f"{PROBE_FILES}/wsprobe_mv.sql"
        # Through the Workspace API, not open(): a folder made by mkdirs is not always visible under /Workspace right away.
        w.workspace.mkdirs(PROBE_FILES.removeprefix("/Workspace"))
        w.workspace.upload(path.removeprefix("/Workspace"), io.BytesIO(
            b"CREATE OR REFRESH MATERIALIZED VIEW wsprobe_mv AS SELECT 1 AS id, current_timestamp() AS ran_at;\n"),
            format=ImportFormat.RAW, overwrite=True)
        pipeline_id = api("POST", "/api/2.0/pipelines", body={
            "name": PROBE_PIPELINE, "catalog": CATALOG, "schema": PROBE_SCHEMA, "serverless": True, "continuous": False,
            "development": True, "channel": "CURRENT", "root_path": PROBE_FILES, "libraries": [{"file": {"path": path}}]})["pipeline_id"]
        log(f"Running probe pipeline {pipeline_id} (1-3 min)...")
        update_id = api("POST", f"/api/2.0/pipelines/{pipeline_id}/updates", body={})["update_id"]
        start = time.time()
        while time.time() - start < 1200:
            state = (api("GET", f"/api/2.0/pipelines/{pipeline_id}/updates/{update_id}").get("update") or {}).get("state")
            if state == "COMPLETED":
                record("Pipeline & sync", check, *both(PASS), f"Completed in {int(time.time() - start)}s")
                return
            if state in ("FAILED", "CANCELED"):
                events = api("GET", f"/api/2.0/pipelines/{pipeline_id}/events",
                             query={"filter": "level='ERROR'", "max_results": 3}).get("events") or []
                raise RuntimeError(f"Update {state}: " + " | ".join((e.get("message") or "")[:200] for e in events))
            time.sleep(15)
        raise TimeoutError("The probe pipeline did not finish in 20 minutes")
    except Exception as e:
        record("Pipeline & sync", check, *both(FAIL), err(e),
               hint(e, "You need to be allowed to create pipelines, serverless pipelines must be enabled, and you need "
                       f"CREATE TABLE + CREATE MATERIALIZED VIEW on {CATALOG}.{PROBE_SCHEMA}."))


def wait_for_app_sp_of(name, timeout_s=180):
    start = time.time()
    while time.time() - start < timeout_s:
        sp = (get_app(name) or {}).get("service_principal_client_id")
        if sp:
            return sp
        time.sleep(10)
    raise TimeoutError(f"{name} got no service principal in {timeout_s}s")


def probe_app():
    """Step 1: create an app (without starting compute), then delete it."""
    check = "Create a Databricks App"
    try:
        api("POST", "/api/2.0/apps", query={"no_compute": "true"},
            body={"name": PROBE_APP, "description": "Workshop preflight probe. Safe to delete."})
        sp = wait_for_app_sp_of(PROBE_APP)
        record("Apps", check, *both(PASS), f"Created {PROBE_APP} (service principal {sp}), deleting it")
    except Exception as e:
        record("Apps", check, *both(FAIL), err(e),
               hint(e, "Databricks Apps must be enabled in the workspace and you must be allowed to create apps. "
                       "Ask a workspace admin. If the app limit is reached, delete unused apps."))
    finally:
        try:
            delete_app(PROBE_APP)
        except Exception:
            pass


def probe_ai():
    check = "AI Functions: ai_analyze_sentiment"
    try:
        s = spark.sql("SELECT ai_analyze_sentiment('I love this product, it works great') AS s").first().s
        record("AI", check, *both(PASS if s else WARN), f"Returned '{s}'")
    except Exception as e:
        record("AI", check, *both(FAIL), err(e),
               hint(e, "AI Functions need Foundation Model APIs in your region (or cross-geography processing enabled by "
                       "an admin). Without it the review_sentiment table in step 4 fails."))


def run(fn):
    try:
        fn()
    except Exception:
        log(f"Unexpected error in {fn.__name__}:\n{traceback.format_exc()}")


try:
    with ThreadPoolExecutor(max_workers=6) as pool:
        side = [pool.submit(run, f) for f in (probe_app, probe_ai, probe_pipeline)]
        run(probe_lakebase)  # the next three need the probe project
        # The catalog and the synced table both attach to the probe branch: create them one after the other.
        lakebase = [pool.submit(run, probe_lakehouse_sync),
                    pool.submit(lambda: (run(probe_lakebase_catalog), run(probe_synced_table)))]
        for f in side + lakebase:
            f.result()
finally:
    log("Cleaning up the probe resources...")
    LEFTOVERS = cleanup_probes(PROBE_TARGET)
    log("Cleanup done." if not LEFTOVERS else f"Cleanup left {len(LEFTOVERS)} item(s), see the report.")

# COMMAND ----------

# MAGIC %md
# MAGIC ### 5. The report

# COMMAND ----------

import html

import pandas as pd

for item in LEFTOVERS:
    record("Cleanup", "Delete probe resources", WARN, WARN, item, "Re-run this notebook, or delete it by hand (its name starts with wsprobe).")

ORDER = {FAIL: 0, WARN: 1, SKIP: 2, PASS: 3, NA: 4}
report = pd.DataFrame(RESULTS)[["area", "check", "sync", "uccat", "detail", "fix"]]


def verdict(col):
    s = set(report[col])
    return "BLOCKED" if FAIL in s else "READY, with warnings" if (WARN in s or SKIP in s) else "READY"


V_SYNC, V_UC = verdict("sync"), verdict("uccat")
COLORS = {PASS: "#1b7f3b", WARN: "#b26a00", FAIL: "#c62828", SKIP: "#6b6b6b", NA: "#9e9e9e",
          "READY": "#1b7f3b", "READY, with warnings": "#b26a00", "BLOCKED": "#c62828"}


def badge(s):
    return f'<span style="color:#fff;background:{COLORS.get(s, "#555")};padding:1px 7px;border-radius:4px;font-weight:600">{s}</span>'


if V_SYNC.startswith("READY"):
    advice = "Use the <b>Lakehouse Sync</b> track: keep <code>FREE_EDITION = False</code> in workshop_variables."
elif V_UC.startswith("READY"):
    advice = ("Lakehouse Sync will not work here, but the <b>UC catalog</b> track will: set <code>FREE_EDITION = True</code> "
              "in workshop_variables.")
else:
    advice = "<b>Neither track can run yet.</b> Fix the FAIL rows below (the Fix column says how), then re-run this notebook."

rows = "".join(
    f"<tr><td>{html.escape(r.area)}</td><td>{html.escape(r.check)}</td><td>{badge(r.sync)}</td><td>{badge(r.uccat)}</td>"
    f"<td style='font-size:12px'>{html.escape(r.detail)}</td><td style='font-size:12px'>{html.escape(r.fix)}</td></tr>"
    for r in report.sort_values(by=["sync", "uccat"], key=lambda c: c.map(ORDER), kind="stable").itertuples())
displayHTML(f"""
<div style="font-family:sans-serif">
  <h2 style="margin-bottom:4px">Workshop preflight for {html.escape(USER_EMAIL)}</h2>
  <div style="font-size:15px;margin:6px 0">Lakehouse Sync track (<code>FREE_EDITION = False</code>): {badge(V_SYNC)}</div>
  <div style="font-size:15px;margin:6px 0">Lakebase as a UC catalog track (<code>FREE_EDITION = True</code>): {badge(V_UC)}</div>
  <p style="font-size:15px">{advice}</p>
  <p style="font-size:12px;color:#555">Checked with CATALOG = {html.escape(CATALOG)}.
  "-" means the check does not apply to that track. Not tested: an app <i>deployment</i> (it needs the Node build, ~5 min).</p>
  <table style="border-collapse:collapse;font-size:13px" border="1" cellpadding="5">
    <tr style="background:#f0f0f0"><th>Area</th><th>Check</th><th>Lakehouse Sync</th><th>UC catalog</th><th>Detail</th><th>Fix</th></tr>
    {rows}
  </table>
</div>""")

print(f"Lakehouse Sync track      (FREE_EDITION = False): {V_SYNC}")
print(f"Lakebase UC catalog track (FREE_EDITION = True) : {V_UC}")
print(re.sub("<[^>]+>", "", advice))
for r in report.itertuples():
    if FAIL in (r.sync, r.uccat):
        print(f"  FAIL  {r.area} / {r.check}\n        {r.detail}\n        Fix: {r.fix}")
