# Databricks notebook source
# MAGIC %md
# MAGIC # Workshop variables: the only file you edit
# MAGIC
# MAGIC Set these **once**. Every notebook in this folder reads them (through `_workshop_config`), so you never type them
# MAGIC again. Leave a value as `""` to use the default printed at the top of each notebook (derived from your username,
# MAGIC so 30 people in one workspace never collide).
# MAGIC
# MAGIC After you change a value, re-run the notebook you are working in from the top.

# COMMAND ----------

# --- How step 4 gets Lakebase data into the lakehouse -----------------------------------------------------------
USE_CDF_PIPELINES = False  # False: step 4 registers Lakebase as a Unity Catalog catalog and the pipeline reads snapshots
#                            through it (works everywhere, including Free Edition; step 5 needs this catalog).
#                            True: step 4 streams every change to Delta with Lakehouse Sync and the pipeline replays it
#                            (needs Postgres 17 and a CATALOG that is not on default storage). Re-run step 4 after changing it.

# --- Unity Catalog ----------------------------------------------------------------------------------------------
CATALOG = "afeng"  # Catalog for the change feed, the pipeline and the synced tables. Must NOT use default storage
#                    (with USE_CDF_PIPELINES = False, "" means the "workspace" catalog).
CDF_SCHEMA = ""  # Schema Lakehouse Sync writes the change feed into (USE_CDF_PIPELINES = True). "" = datacart_cdf_<username>
GOLD_SCHEMA = ""  # Schema for the pipeline tables and synced tables.     "" = datacart_gold_<username>

# --- Lakebase ----------------------------------------------------------------------------------------------------
PROJECT_NAME = ""  # Your Lakebase project (create it by hand, or run 00). "" = datacart-workshop-<username>
BRANCH = "production"  # Branch the app and the notebooks use

# --- Databricks App ----------------------------------------------------------------------------------------------
APP_NAME = ""  # "" = datacart-<username>-<4 chars>

# --- Step 5: LTAP, live analytics on Lakebase with Lakehouse//RT (needs the Lakehouse//RT Beta; not on Free Edition) -
LTAP_SCHEMA = ""  # Schema in CATALOG for the mock ERP / CRM / ad / sales-history Delta tables. "" = datacart_ltap_<username>
RT_WAREHOUSE_ID = ""  # ID of a Real-Time warehouse you created by hand. "" = step 5 creates RT_WAREHOUSE_NAME for you
RT_WAREHOUSE_NAME = ""  # Real-Time (Lakehouse//RT) SQL warehouse step 5 creates.     "" = datacart-rt-<username>
RT_WAREHOUSE_SIZE = "Small"  # Small, Medium, Large or X-Large
COMMAND_CENTRE_APP_NAME = ""  # The live ops app.                                        "" = datacart-cc-<username>-<4 chars>
LTAP_TIMEZONE = "UTC"  # IANA timezone of the business day ("today", same time last year), e.g. "Australia/Sydney"

# --- Step 6: traffic (06_ltap_traffic) -------------------------------------------------------------------------------
TRAFFIC_ORDERS_PER_SECOND = 15  # Steady checkout rate. Lakehouse//RT reads slow down as recent writes pile up, see 05
TRAFFIC_MINUTES = 10  # Stop by itself after this long (or press Interrupt). 0 = run until you interrupt it
TRAFFIC_BACKFILL_HOURS = 2  # On start, fill in simulated orders since the last run, at most this far back (0 = never)
TRAFFIC_FLASH_SALES_AT = [2, 6]  # Minutes after start to run a 90 s flash sale (3x traffic on one category). [] = none
TRAFFIC_STOCKOUT_AT = [4]  # Minutes after start to hammer one long-lead product for 3 min.                  [] = none

# --- Cleanup (99_cleanup only) ---------------------------------------------------------------------------------------
DELETE_APP = True  # Delete the DataCart app
DELETE_LAKEBASE_PROJECT = True  # Delete AND purge the Lakebase project (every branch and row in it)
DELETE_LTAP = True  # Delete the Command Centre app, LTAP_SCHEMA and the warehouse step 5 created (never RT_WAREHOUSE_ID)
