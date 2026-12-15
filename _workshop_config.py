# Databricks notebook source
# MAGIC %md
# MAGIC # Workshop config (shared by every notebook)
# MAGIC
# MAGIC **You do not edit or run this notebook.** Every workshop notebook pulls it in with `%run ./_workshop_config`.
# MAGIC It reads your values from `workshop_variables`, fills in per-user defaults for anything you left blank, and
# MAGIC defines the small helpers the notebooks use (Databricks Apps API, Lakebase connections, grants).
# MAGIC
# MAGIC | Resource | Default name |
# MAGIC |---|---|
# MAGIC | Lakebase project | `datacart-workshop-<user>` (`production` branch, `databricks_postgres` database) |
# MAGIC | App tables in Postgres | schema `ecommerce` |
# MAGIC | Databricks App | `datacart-<user>-<hash>` |
# MAGIC | Change feed (Lakehouse Sync) | `<catalog>.datacart_cdf_<user>.lb_<table>_history` |
# MAGIC | Pipeline + synced tables | `<catalog>.datacart_gold_<user>`, synced into Postgres schema `datacart_gold_<user>` |
# MAGIC | UC catalog over Lakebase | `datacart_pg_<user>` (registered in step 4 when `USE_CDF_PIPELINES = False`; step 5 reads it with Lakehouse//RT) |
# MAGIC | Mock lakehouse tables (step 5) | `<catalog>.datacart_ltap_<user>` |
# MAGIC | Real-Time warehouse (step 5) | `datacart-rt-<user>` |
# MAGIC | Command Centre app (step 5) | `datacart-cc-<user>-<hash>` |

# COMMAND ----------

# MAGIC %run ./workshop_variables

# COMMAND ----------

import hashlib
import json
import os
import re
import time
from datetime import datetime, timezone

from databricks.sdk import WorkspaceClient
from databricks.sdk.errors import NotFound

try:
    from databricks.sdk.service import postgres
except ImportError as e:
    raise ImportError(
        "These notebooks need serverless environment version 6 or later: open the Environment side panel and pick it. "
        "Older environments ship a Databricks SDK without the Lakebase API."
    ) from e

w = WorkspaceClient()
USER_EMAIL = w.current_user.me().user_name
_local = USER_EMAIL.split("@", 1)[0].lower()
USER_SLUG = re.sub(r"[^a-z0-9]+", "_", _local).strip("_")  # for Unity Catalog / Postgres names
USER_DASH = re.sub(r"[^a-z0-9-]+", "-", _local).strip("-")  # for Lakebase project / app names
_HASH4 = hashlib.sha1(USER_EMAIL.lower().encode()).hexdigest()[:4]
WORKSPACE_HOST = w.config.host.rstrip("/")


def _value(name, default):
    v = globals().get(name)
    return v.strip() if isinstance(v, str) and v.strip() else default


USE_CDF_PIPELINES = bool(globals().get("USE_CDF_PIPELINES", False))  # False: step 4 reads Lakebase through a UC catalog
CATALOG = _value("CATALOG", "" if USE_CDF_PIPELINES else "workspace")
CDF_SCHEMA = _value("CDF_SCHEMA", f"datacart_cdf_{USER_SLUG}")
GOLD_SCHEMA = _value("GOLD_SCHEMA", f"datacart_gold_{USER_SLUG}")
PROJECT_NAME = _value("PROJECT_NAME", f"datacart-workshop-{USER_DASH}"[:63].rstrip("-"))
BRANCH = _value("BRANCH", "production")
APP_NAME = _value("APP_NAME", f"datacart-{USER_DASH[:14].strip('-')}-{_HASH4}")
LTAP_SCHEMA = _value("LTAP_SCHEMA", f"datacart_ltap_{USER_SLUG}")
RT_WAREHOUSE_ID = _value("RT_WAREHOUSE_ID", "")
RT_WAREHOUSE_NAME = _value("RT_WAREHOUSE_NAME", f"datacart-rt-{USER_DASH}")
RT_WAREHOUSE_SIZE = _value("RT_WAREHOUSE_SIZE", "Small")
COMMAND_CENTRE_APP_NAME = _value("COMMAND_CENTRE_APP_NAME", f"datacart-cc-{USER_DASH[:11].strip('-')}-{_HASH4}")
LTAP_TIMEZONE = _value("LTAP_TIMEZONE", "UTC")
TRAFFIC_ORDERS_PER_SECOND = float(globals().get("TRAFFIC_ORDERS_PER_SECOND", 15) or 0)
TRAFFIC_MINUTES = float(globals().get("TRAFFIC_MINUTES", 10) or 0)
TRAFFIC_BACKFILL_HOURS = float(globals().get("TRAFFIC_BACKFILL_HOURS", 2) or 0)
TRAFFIC_FLASH_SALES_AT = sorted(float(m) for m in (globals().get("TRAFFIC_FLASH_SALES_AT") or []))
TRAFFIC_STOCKOUT_AT = sorted(float(m) for m in (globals().get("TRAFFIC_STOCKOUT_AT") or []))
DELETE_APP = bool(globals().get("DELETE_APP", True))
DELETE_LTAP = bool(globals().get("DELETE_LTAP", True))
DELETE_LAKEBASE_PROJECT = bool(globals().get("DELETE_LAKEBASE_PROJECT", True))

for _name, _val in {"CDF_SCHEMA": CDF_SCHEMA, "GOLD_SCHEMA": GOLD_SCHEMA, "LTAP_SCHEMA": LTAP_SCHEMA}.items():
    if not re.fullmatch(r"[a-z_][a-z0-9_]*", _val):
        raise ValueError(f"{_name}='{_val}': use lowercase letters, digits and underscores (it is also a Postgres schema name).")
for _name, _val in {"APP_NAME": APP_NAME, "COMMAND_CENTRE_APP_NAME": COMMAND_CENTRE_APP_NAME}.items():
    if not re.fullmatch(r"[a-z][a-z0-9-]{0,28}[a-z0-9]", _val):
        raise ValueError(f"{_name}='{_val}': 2-30 lowercase letters, digits or hyphens, starting with a letter.")

PG_DATABASE = "databricks_postgres"  # the database every new Lakebase project starts with
PG_SCHEMA = "ecommerce"  # the app's tables, same schema name as in PGlite
APP_TABLES = ["customers", "products", "inventory", "orders", "order_items", "cart_items", "reviews", "purchase_orders"]
INSIGHTS_TABLE = "product_insights"
SENTIMENT_TABLE = "review_sentiment"
PIPELINE_NAME = f"datacart-analytics-{USER_DASH}"
LAKEBASE_CATALOG = f"datacart_pg_{USER_SLUG}"  # UC catalog over your Lakebase database (step 4 with USE_CDF_PIPELINES = False)


def notebook_dir():
    path = dbutils.notebook.entry_point.getDbutils().notebook().getContext().notebookPath().get()
    return "/Workspace" + path.rsplit("/", 1)[0]


REPO_DIR = notebook_dir()
APP_SOURCE_PATH = f"{REPO_DIR}/app"
COMMAND_CENTRE_SOURCE_PATH = f"{REPO_DIR}/command_centre"
PIPELINE_SOURCE_PATH = f"{REPO_DIR}/pipeline"
# Shared datasets live in pipeline/; the <table>_current tables (and review_sentiment) depend on where the changes come from.
PIPELINE_MODES = {True: "lakehouse_sync", False: "lakebase_catalog"}  # USE_CDF_PIPELINES -> pipeline/<folder>
PIPELINE_MODE_PATH = f"{PIPELINE_SOURCE_PATH}/{PIPELINE_MODES[USE_CDF_PIPELINES]}"

# COMMAND ----------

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
            print(f"[{int(time.time() - start)}s] {what} is not ready yet, waiting... ({str(e)[:100]})")
            time.sleep(poll_s)


def show_link(label, url):
    print(f"{label}: {url}" if url else f"{label}: (not ready yet)")
    if url:
        try:
            displayHTML(f'<div style="margin:4px 0"><b>{label}:</b> <a href="{url}" target="_blank">{url}</a></div>')
        except NameError:
            pass


def catalog_explorer_url(catalog, schema=None, table=None):
    return f"{WORKSPACE_HOST}/explore/data/" + "/".join(p for p in (catalog, schema, table) if p)


# COMMAND ----------

# ---- Databricks Apps ----


def get_app(name=None):
    try:
        return api("GET", f"/api/2.0/apps/{name or APP_NAME}")
    except NotFound:
        return None


def wait_for_app_compute(timeout_s=900, poll_s=15, name=None):
    name = name or APP_NAME
    start = time.time()
    while time.time() - start < timeout_s:
        state = ((get_app(name) or {}).get("compute_status") or {}).get("state")
        print(f"[{int(time.time() - start)}s] {name} compute: {state}")
        if state == "ACTIVE":
            return
        if state == "STOPPED":
            api("POST", f"/api/2.0/apps/{name}/start")
        time.sleep(poll_s)
    raise TimeoutError(f"{name} compute did not become ACTIVE in time. Re-run this cell.")


def set_app_resources(resources, name=None):
    name = name or APP_NAME
    app = get_app(name) or {}
    retry_until_ready(
        lambda: api("PATCH", f"/api/2.0/apps/{name}",
                    body={"name": name, "description": app.get("description", ""), "resources": resources}),
        what=f"{name} resources",
    )
    print(f"{name} resources: " + (", ".join(r["name"] for r in resources) or "(none)"))


def wait_for_app_sp(timeout_s=300, poll_s=10, name=None):
    name = name or APP_NAME
    start = time.time()
    while True:
        sp = (get_app(name) or {}).get("service_principal_client_id")
        if sp:
            return sp
        if time.time() - start > timeout_s:
            raise TimeoutError(f"{name} has no service principal yet. Wait a minute and re-run this cell.")
        time.sleep(poll_s)


def app_env(target=None):
    """The complete environment for a deployment. With a Lakebase target, the app switches from PGlite to Lakebase."""
    env = {"USE_LAKEBASE": "false", "ANALYTICS_SCHEMA": GOLD_SCHEMA}
    if target:
        env.update({"USE_LAKEBASE": "true", "LAKEBASE_ENDPOINT": target["endpoint"]})
    return env


def deploy_app(env, name=None, source_code_path=None):
    """Deploy a snapshot of the app folder. env is sent with the request and replaces the env list in app.yaml for this
    deployment (the command still comes from app.yaml), so one source folder serves every participant and every step."""
    name = name or APP_NAME
    body = {"source_code_path": source_code_path or APP_SOURCE_PATH, "mode": "SNAPSHOT",
            "env_vars": [{"name": k, "value": str(v)} for k, v in env.items()]}
    dep = retry_until_ready(lambda: api("POST", f"/api/2.0/apps/{name}/deployments", body=body),
                            what=f"{name} deployment slot")
    print(f"{name}: deployment {dep.get('deployment_id')} started (the platform installs and builds the app, ~3-5 min)")
    return dep


def wait_for_deployment(deployment_id, timeout_s=1200, poll_s=15, name=None):
    name = name or APP_NAME
    start = time.time()
    while time.time() - start < timeout_s:
        app = get_app(name) or {}
        active, pending = app.get("active_deployment") or {}, app.get("pending_deployment") or {}
        dep = pending if pending.get("deployment_id") == deployment_id else active
        state = (dep.get("status") or {}).get("state")
        app_state = (app.get("app_status") or {}).get("state")
        print(f"[{int(time.time() - start)}s] deployment: {state} | app: {app_state}")
        if dep.get("deployment_id") == deployment_id and state == "SUCCEEDED" and app_state == "RUNNING":
            return app
        if dep.get("deployment_id") == deployment_id and state == "FAILED":
            raise RuntimeError(f"Deployment failed: {(dep.get('status') or {}).get('message')}. "
                               f"Open the app's Logs tab: {WORKSPACE_HOST}/apps/{name}/logs")
        time.sleep(poll_s)
    raise TimeoutError("The deployment is still running. Re-run this cell.")


# COMMAND ----------

# ---- Lakebase ----


def find_project(name=None):
    """Accepts a project ID, projects/<id>, the display name from the Lakebase UI, or the project UUID."""
    key = (name or PROJECT_NAME).strip().removeprefix("projects/")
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


def _endpoint_type(e):
    return (e.status.endpoint_type if e.status else None) or (e.spec.endpoint_type if e.spec else None)


def lakebase_target(project_name=None, branch=None):
    """Everything needed to connect: resource paths, the Postgres database name and the endpoint hostname."""
    project = find_project(project_name)
    if project is None:
        raise RuntimeError(
            f"No Lakebase project called '{project_name or PROJECT_NAME}'. Create it by hand (see 00_optional_lakebase_project_setup) "
            "or run that notebook, then set PROJECT_NAME in workshop_variables."
        )
    branch_path = f"{project.name}/branches/{branch or BRANCH}"
    w.postgres.get_branch(name=branch_path)
    databases = [d for d in w.postgres.list_databases(parent=branch_path) if d.status and d.status.postgres_database == PG_DATABASE]
    if not databases:
        raise RuntimeError(f"Database {PG_DATABASE} not found on {branch_path}.")
    endpoints = [e for e in w.postgres.list_endpoints(parent=branch_path) if _endpoint_type(e) == postgres.EndpointType.ENDPOINT_TYPE_READ_WRITE]
    if not endpoints:
        raise RuntimeError(f"{branch_path} has no read-write compute yet. Wait for it in the Lakebase UI, then re-run.")
    endpoint = w.postgres.get_endpoint(name=endpoints[0].name)
    host = endpoint.status.hosts.host if endpoint.status and endpoint.status.hosts else None
    if not host:
        raise RuntimeError(f"{endpoint.name} has no hostname yet. Wait a minute and re-run.")
    return {
        "project": project.name,
        "project_id": project.name.removeprefix("projects/"),
        "pg_version": project.status.pg_version if project.status else None,
        "branch": branch_path,
        "branch_id": branch_path.rsplit("/", 1)[-1],
        "database": databases[0].name,  # resource path, e.g. projects/p/branches/b/databases/databricks-postgres
        "endpoint": endpoint.name,
        "host": host,
    }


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


def pg_query(conn, query, params=None):
    import pandas as pd

    with conn.cursor() as cur:
        cur.execute(query, params)
        return pd.DataFrame(cur.fetchall(), columns=[d.name for d in cur.description])


def ensure_app_role(target, sp_client_id):
    """Binding Lakebase to the app normally creates the app's Postgres login. Create it here if it is missing."""
    with pg_connect(target) as conn:
        if conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (sp_client_id,)).fetchone():
            return
    print(f"Creating the Postgres role for service principal {sp_client_id} on {target['branch']}...")
    w.postgres.create_role(
        parent=target["branch"],
        role=postgres.Role(spec=postgres.RoleRoleSpec(
            postgres_role=sp_client_id,
            identity_type=postgres.RoleIdentityType.SERVICE_PRINCIPAL,
            auth_method=postgres.RoleAuthMethod.LAKEBASE_OAUTH_V1,
        )),
    ).wait()


def grant_schema(conn, schema, role, privileges="SELECT, INSERT, UPDATE, DELETE", sequences=True):
    """USAGE on the schema plus table (and sequence) privileges, now and for tables you create in it later."""
    from psycopg import sql

    ident = sql.Identifier
    conn.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(ident(schema), ident(role)))
    conn.execute(sql.SQL("GRANT " + privileges + " ON ALL TABLES IN SCHEMA {} TO {}").format(ident(schema), ident(role)))
    conn.execute(sql.SQL("ALTER DEFAULT PRIVILEGES IN SCHEMA {} GRANT " + privileges + " ON TABLES TO {}").format(ident(schema), ident(role)))
    if sequences:
        conn.execute(sql.SQL("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA {} TO {}").format(ident(schema), ident(role)))
        conn.execute(sql.SQL("ALTER DEFAULT PRIVILEGES IN SCHEMA {} GRANT USAGE, SELECT ON SEQUENCES TO {}").format(ident(schema), ident(role)))


def ensure_lakebase_catalog(target):
    """Register the Lakebase database as a Unity Catalog catalog (read-only, queries run against live Postgres)."""
    try:
        w.postgres.get_catalog(name=f"catalogs/{LAKEBASE_CATALOG}")
        print(f"Catalog {LAKEBASE_CATALOG} already exists.")
    except NotFound:
        if spark.sql(f"SHOW CATALOGS LIKE '{LAKEBASE_CATALOG}'").count():
            print(f"Catalog {LAKEBASE_CATALOG} already exists (registered from Catalog Explorer).")
            return
        print(f"Registering {target['branch']} / {PG_DATABASE} as catalog {LAKEBASE_CATALOG} ...")
        w.postgres.create_catalog(
            catalog_id=LAKEBASE_CATALOG,
            catalog=postgres.Catalog(spec=postgres.CatalogCatalogSpec(branch=target["branch"], postgres_database=PG_DATABASE)),
        ).wait()
        print(f"Catalog {LAKEBASE_CATALOG} created.")


def read_repo_file(relative_path):
    with open(f"{REPO_DIR}/{relative_path}") as f:
        return f.read()


# COMMAND ----------

print(f"Hello {USER_EMAIL}. Your workshop settings (from workshop_variables):")
print(f"  USE_CDF_PIPELINES : {USE_CDF_PIPELINES}  (step 4: " + ("Lakehouse Sync change feed + pipeline)" if USE_CDF_PIPELINES
      else f"Lakebase registered as UC catalog {LAKEBASE_CATALOG}, pipeline reads snapshots)"))
print(f"  CATALOG       : {CATALOG or '(not set: set CATALOG in workshop_variables)'}")
print(f"  CDF_SCHEMA    : {CDF_SCHEMA}")
print(f"  GOLD_SCHEMA   : {GOLD_SCHEMA}")
print(f"  PROJECT_NAME  : {PROJECT_NAME}")
print(f"  BRANCH        : {BRANCH}")
print(f"  APP_NAME      : {APP_NAME}")
print(f"  Step 5 (LTAP) : schema {CATALOG or '<CATALOG>'}.{LTAP_SCHEMA}, warehouse {RT_WAREHOUSE_ID or RT_WAREHOUSE_NAME}, "
      f"app {COMMAND_CENTRE_APP_NAME}, timezone {LTAP_TIMEZONE}")
