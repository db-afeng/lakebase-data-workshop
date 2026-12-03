# DataCart storefront (AppKit)

The workshop app: a small storefront built with [Databricks AppKit](https://developers.databricks.com/docs/appkit/v0/)
(Express server + React client). Shoppers browse products, fill a cart, check out and write reviews.

The workshop notebooks deploy this folder through the Apps API. You do not need to run anything here to follow the
workshop. This README is for working on the app itself.

## How storage works

| `USE_LAKEBASE`  | Backend                                                                                                                                   | Set by      |
| --------------- | ----------------------------------------------------------------------------------------------------------------------------------------- | ----------- |
| unset / `false` | In-process [PGlite](https://pglite.dev) (`memory://`). Runs `db/schema.sql` and `db/seed.sql` at startup, and loses everything on restart | notebook 01 |
| `true`          | Lakebase through the AppKit `lakebase()` plugin, as the app's service principal. Needs a `postgres` app resource and `LAKEBASE_ENDPOINT`  | notebook 03 |

The routes (`server/routes.ts`) only see the small `Db` interface in `server/db.ts`, so the SQL is the same on both.

**Optional features.** `server/features.ts` checks every 30 seconds whether the app can read the synced tables
`<ANALYTICS_SCHEMA>.product_insights_synced` and `<ANALYTICS_SCHEMA>.review_sentiment_synced` (built in notebook 04).
Until it can, the Insights tab, the best-seller badges and the review sentiment filter stay hidden, and nothing errors.

## Files

| Path                           | What                                                                                 |
| ------------------------------ | ------------------------------------------------------------------------------------ |
| `db/schema.sql`, `db/seed.sql` | Schema `ecommerce` and seed data, used by PGlite **and** by notebook 02 for Lakebase |
| `db/generate_seed.py`          | Regenerates `seed.sql` deterministically (`python db/generate_seed.py`)              |
| `server/server.ts`             | AppKit entry: picks the backend and registers the routes                             |
| `server/routes.ts`             | REST API: products, cart, checkout, orders, reviews, insights                        |
| `client/src/`                  | React client (react-router, `@databricks/appkit-ui` components)                      |

## Local development

Needs Node.js 22+ and pnpm. AppKit always authenticates to Databricks, so set a CLI profile in `.env`:

```bash
cp .env.example .env          # then set DATABRICKS_CONFIG_PROFILE=<your profile>
pnpm install
pnpm run dev                  # PGlite, hot reload, http://localhost:8000
```

To run against Lakebase locally, add `USE_LAKEBASE=true`, `LAKEBASE_ENDPOINT`, `PGHOST`, `PGPORT=5432`,
`PGDATABASE=databricks_postgres` and `PGSSLMODE=require` to `.env`. You connect as yourself, so you need access to the
project (its owner has it).

Checks: `pnpm run typecheck`, `pnpm run lint`, `pnpm run build`, or `databricks apps validate --profile <profile>`.
