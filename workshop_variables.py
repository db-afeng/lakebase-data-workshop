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

# --- Workspace ---------------------------------------------------------------------------------------------------
FREE_EDITION = False  # True on Databricks Free Edition: step 4 reads Lakebase through a UC catalog (no Lakehouse Sync)

# --- Unity Catalog ----------------------------------------------------------------------------------------------
CATALOG = "afeng"  # Catalog for the change feed, the pipeline and the synced tables. Must NOT use default storage
#                    (except with FREE_EDITION = True, where "" means the "workspace" catalog).
CDF_SCHEMA = ""  # Schema Lakehouse Sync writes the change feed into.   "" = datacart_cdf_<username>
GOLD_SCHEMA = ""  # Schema for the pipeline tables and synced tables.     "" = datacart_gold_<username>

# --- Lakebase ----------------------------------------------------------------------------------------------------
PROJECT_NAME = ""  # Your Lakebase project (create it by hand, or run 00). "" = datacart-workshop-<username>
BRANCH = "production"  # Branch the app and the notebooks use

# --- Databricks App ----------------------------------------------------------------------------------------------
APP_NAME = ""  # "" = datacart-<username>-<4 chars>

# --- Cleanup (99_cleanup only) ---------------------------------------------------------------------------------------
DELETE_APP = True  # Delete the DataCart app
DELETE_LAKEBASE_PROJECT = True  # Delete AND purge the Lakebase project (every branch and row in it)
