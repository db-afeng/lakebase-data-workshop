# Lakebase data workshop

Build an app on Lakebase, then move data both ways between the app's Postgres database and the lakehouse.

Participants deploy **DataCart**, a storefront built with Databricks AppKit. It starts on an in-memory PGlite
database, then moves onto **Lakebase** with a feature flag. The app's changes stream into Delta with **Lakehouse Sync**.
An **SDP pipeline** rebuilds the current state incrementally and computes two gold tables, and **synced tables** bring
those back into Lakebase, where the app switches on new features by itself.

```
 DataCart app ──writes──> Lakebase (ecommerce.*) ──Lakehouse Sync──> Delta lb_<table>_history
      ^                                                                   │  SDP pipeline (pipeline/)
      │                                                                   v
      └──reads── Lakebase (<gold>.*_synced) <──synced tables── Delta <table>_current, product_insights, review_sentiment
```

## Notebooks

| Notebook | What happens | Time |
|---|---|---|
| `workshop_variables` | **The only file participants edit**: catalog, schemas, Lakebase project, app name, cleanup flags | 1 min |
| `00_optional_lakebase_project_setup` | Creates the Lakebase project (Postgres 17). Usually done by hand in the Lakebase UI instead | 2 min |
| `01_workshop_setup` | Creates the Unity Catalog schemas used later, then the app, deployed on PGlite | 6 min |
| `02_seed_lakebase` | Creates the app's tables in Lakebase from `app/db/schema.sql`, loads `app/db/seed.sql`, and sets `REPLICA IDENTITY FULL` | 3 min |
| `03_redeploy_app_with_lakebase` | Adds the `postgres` app resource and grants, then redeploys with `USE_LAKEBASE=true` | 6 min |
| `04_lakehouse_sync_pipeline` | Starts with the **Lakehouse Sync UI steps**. Then the SDP pipeline (AUTO CDC current state, `product_insights`, `ai_analyze_sentiment` reviews), two synced tables back to Lakebase, grants, and the close-the-loop refresh | 15 min |
| `99_cleanup` | Removes everything the workshop created | 3 min |
| `_workshop_config` | Shared config and helpers, pulled in by every notebook (`%run`). Not run directly | |

## Prerequisites

- A workspace with Lakebase Autoscaling, Databricks Apps, serverless notebooks (**environment version 6+**),
  serverless SDP pipelines and AI Functions (`ai_analyze_sentiment`).
- A Unity Catalog catalog where participants can create schemas. It must **not** use default storage, because
  Lakehouse Sync does not support catalogs on default storage.
- One Lakebase project per participant, on **Postgres 17** (required for Lakehouse Sync). They create it in the UI, or
  run notebook 00.
- Optional (step 2, by hand): `CREATE CATALOG` on the metastore, to register the Lakebase database as a UC catalog.

## Databricks Free Edition

Free Edition has Lakebase, Apps, serverless pipelines, AI Functions and synced tables, but every catalog is on default
storage, so **Lakehouse Sync is not available**. Set `FREE_EDITION = True` in `workshop_variables` (leave `CATALOG` as
`""` to use the `workspace` catalog). Steps 1-3 are unchanged. In step 4 the notebook registers the Lakebase database as
a Unity Catalog catalog (`datacart_pg_<user>`) instead of starting a sync, and the pipeline builds `<table>_current` with
`AUTO CDC FROM SNAPSHOT` from it (`pipeline/free_edition/`). Everything downstream (gold tables, synced tables, the app)
is the same. What you lose: the change-by-change history tables, and `review_sentiment` is recomputed on each update
instead of streamed.

## Running the workshop

1. Each participant clones this repo as a **Git folder** in their workspace. The notebooks deploy the app straight
   from `app/` in that folder.
2. Each participant sets `CATALOG` (and optionally `PROJECT_NAME`) in `workshop_variables`.
3. Run the notebooks in order, attached to serverless compute.

Default names are derived from the participant's username, so many people can share one catalog and workspace:
project `datacart-workshop-<user>`, app `datacart-<user>-<hash>`, schemas `datacart_cdf_<user>` and
`datacart_gold_<user>`, pipeline `datacart-analytics-<user>`.

## Repo layout

| Path | What |
|---|---|
| `app/` | The AppKit app. See `app/README.md` |
| `app/db/` | Schema and seed SQL shared by PGlite and Lakebase, and the seed generator |
| `pipeline/` | SDP, one dataset per file. `product_insights.sql` (MV) is shared. `lakehouse_sync/`: `<table>_current` (AUTO CDC from the change feed) and `review_sentiment` (streaming, AI). `free_edition/`: `<table>_current` (AUTO CDC FROM SNAPSHOT over the Lakebase catalog, Python) and `review_sentiment` (MV, AI) |
