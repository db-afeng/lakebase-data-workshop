# Lakebase data workshop

Build an app on Lakebase, then move data both ways between the app's Postgres database and the lakehouse.

Participants deploy **DataCart**, a storefront built with Databricks AppKit. It starts on an in-memory PGlite
database, then moves onto **Lakebase** with a feature flag. The lakehouse reads the app's tables through a **Unity
Catalog catalog** over Lakebase (or, with `USE_CDF_PIPELINES = True`, a **Lakehouse Sync** change feed). An **SDP
pipeline** rebuilds the current state incrementally and computes two gold tables, and **synced tables** bring those back
into Lakebase, where the app switches on new features by itself. Steps 5-6 then run live analytics on the same tables
with a **Real-Time (Lakehouse//RT) warehouse** and no pipeline at all (**LTAP**).

```
 DataCart app ──writes──> Lakebase (ecommerce.*) ──UC catalog (or Lakehouse Sync)──> lakehouse
      ^                                                                   │  SDP pipeline (pipeline/)
      │                                                                   v
      └──reads── Lakebase (<gold>.*_synced) <──synced tables── Delta <table>_current, product_insights, review_sentiment
```

![Step 5: live analytics on the storefront's own tables](images/ltap_architecture.svg)

## Notebooks

| Notebook | What happens | Time |
|---|---|---|
| `workshop_variables` | **The only file participants edit**: catalog, schemas, Lakebase project, app name, `USE_CDF_PIPELINES`, step 5-6 settings, cleanup flags | 1 min |
| `00_optional_lakebase_project_setup` | Creates the Lakebase project (Postgres 17). Usually done by hand in the Lakebase UI instead | 2 min |
| `01_workshop_setup` | Creates the Unity Catalog schemas used later, then the app, deployed on PGlite | 6 min |
| `02_seed_lakebase` | Creates the app's tables in Lakebase from `app/db/schema.sql` (including what steps 5-6 use), loads `app/db/seed.sql` and 50k simulated shoppers, and sets `REPLICA IDENTITY FULL` | 3 min |
| `03_redeploy_app_with_lakebase` | Adds the `postgres` app resource and grants, then redeploys with `USE_LAKEBASE=true` | 6 min |
| `04_lakebase_to_lakehouse` | Lakebase into the lakehouse: registers the database as a UC catalog (default), or, with `USE_CDF_PIPELINES = True`, starts from the **Lakehouse Sync UI steps**. Then the SDP pipeline (AUTO CDC current state, `product_insights`, `ai_analyze_sentiment` reviews), two synced tables back to Lakebase, grants, and the close-the-loop refresh. Safe to re-run after switching `USE_CDF_PIPELINES` | 15 min |
| `05_ltap_command_centre` | **LTAP**: builds mock ERP/CRM/ad/sales-history Delta tables, creates a **Real-Time (Lakehouse//RT) warehouse** (or checks yours, `RT_WAREHOUSE_ID`), and deploys the **DataCart Command Centre** app, which queries live Postgres rows joined with Delta every second. Reads the catalog from step 4 and changes nothing in Lakebase | 15 min |
| `06_ltap_traffic` | Stocks the shelves, fills in recent order history, then runs simulated Black Friday traffic straight into Lakebase (orders, carts, fulfilment, restocks, flash sales, a stockout) until you interrupt it or `TRAFFIC_MINUTES` pass | 10 min |
| `99_cleanup` | Removes everything the workshop created | 3 min |
| `_workshop_config` | Shared config and helpers, pulled in by every notebook (`%run`). Not run directly | |
| `_ltap_config` | Shared by 02, 05 and 06: the simulated business (products, tiers, campaigns), SQL generators and Real-Time warehouse helpers | |

## Prerequisites

- A workspace with Lakebase Autoscaling, Databricks Apps, serverless notebooks (**environment version 6+**),
  serverless SDP pipelines and AI Functions (`ai_analyze_sentiment`).
- A Unity Catalog catalog where participants can create schemas. For Lakehouse Sync (`USE_CDF_PIPELINES = True`) and
  for steps 5-6 it must **not** use default storage.
- `CREATE CATALOG` on the metastore: step 4 registers each participant's Lakebase database as a UC catalog (the
  default, `USE_CDF_PIPELINES = False`).
- One Lakebase project per participant, on **Postgres 17** (required for Lakehouse Sync). They create it in the UI, or
  run notebook 00.
- Steps 5-6 only: a workspace enrolled in the **Lakehouse//RT** and **Lakebase LTAP** Betas (not Free Edition), and
  permission to create SQL warehouses (or a Real-Time warehouse each participant can manage, set in `RT_WAREHOUSE_ID`).

## Two ways from Lakebase to the lakehouse: `USE_CDF_PIPELINES`

| | `False` (default) | `True` |
|---|---|---|
| Step 4 reads Lakebase through | a Unity Catalog catalog `datacart_pg_<user>` (live, read-only) | a Lakehouse Sync change feed `<CATALOG>.<CDF_SCHEMA>.lb_<table>_history` |
| `<table>_current` built with | `AUTO CDC FROM SNAPSHOT` (`pipeline/lakebase_catalog/`) | `AUTO CDC` over the change feed (`pipeline/lakehouse_sync/`) |
| `review_sentiment` | materialized view, recomputed each update | streaming table, each review analyzed once |
| Needs | `CREATE CATALOG` | Postgres 17, a catalog not on default storage, one UI step |
| Free Edition | yes | no (every catalog is on default storage) |
| Steps 5-6 | yes (they read the same catalog) | run step 4 with `False` first |

Everything downstream (gold tables, synced tables, the app) is the same. Switching and re-running
`04_lakebase_to_lakehouse` is safe: it points the pipeline at the other source and fully refreshes it once.

On **Databricks Free Edition**, leave `USE_CDF_PIPELINES = False` and `CATALOG = ""` (the `workspace` catalog). Steps 1-4
work as is; steps 5-6 need the Lakehouse//RT Beta, which Free Edition doesn't have.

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
| `command_centre/` | Step 5's live ops app (AppKit). Tile queries in `server/queries/*.sql`, grouped into statements by `groups.json` |
| `app/db/` | Schema and seed SQL shared by PGlite and Lakebase (including the columns, `purchase_orders` table and traffic functions steps 5-6 use), and the seed generator |
| `images/` | Diagrams shown in the notebooks |
| `pipeline/` | SDP, one dataset per file. `product_insights.sql` (MV) is shared. `lakehouse_sync/`: `<table>_current` (AUTO CDC from the change feed) and `review_sentiment` (streaming, AI). `lakebase_catalog/`: `<table>_current` (AUTO CDC FROM SNAPSHOT over the Lakebase catalog, Python) and `review_sentiment` (MV, AI) |
