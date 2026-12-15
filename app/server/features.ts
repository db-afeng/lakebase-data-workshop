/**
 * Optional features that light up once the lakehouse sends data back to Lakebase (notebook 04).
 *
 * Both tables are Lakebase *synced tables*: Delta tables built by the SDP pipeline and copied into Postgres under
 * the schema named by ANALYTICS_SCHEMA. Until they exist, and until the app's service principal may read them,
 * the app hides the matching UI. It never errors because a table is missing.
 */
import type { Db } from './db';

export const ANALYTICS_SCHEMA = process.env.ANALYTICS_SCHEMA || '';
export const INSIGHTS_TABLE = 'product_insights_synced';
export const SENTIMENT_TABLE = 'review_sentiment_synced';

const SAFE_IDENT = /^[a-z_][a-z0-9_]*$/;

export function qualified(table: string): string | null {
  if (!ANALYTICS_SCHEMA || !SAFE_IDENT.test(ANALYTICS_SCHEMA)) return null;
  return `"${ANALYTICS_SCHEMA}"."${table}"`;
}

export interface Features {
  insights: boolean;
  sentiment: boolean;
}

const TTL_MS = 30_000;
let cache: { at: number; value: Features } | null = null;
let refreshing: Promise<Features> | null = null;

async function readable(db: Db, table: string): Promise<boolean> {
  const name = qualified(table);
  if (!name || db.kind !== 'lakebase') return false;
  try {
    // A real read is the simplest honest check: it fails if the table is missing OR if we lack USAGE/SELECT.
    await db.query(`SELECT 1 FROM ${name} LIMIT 1`);
    return true;
  } catch {
    return false;
  }
}

function refresh(db: Db): Promise<Features> {
  refreshing ??= Promise.all([readable(db, INSIGHTS_TABLE), readable(db, SENTIMENT_TABLE)])
    .then(([insights, sentiment]) => {
      cache = { at: Date.now(), value: { insights, sentiment } };
      return cache.value;
    })
    .finally(() => {
      refreshing = null;
    });
  return refreshing;
}

/**
 * Which synced tables the app can read. Only the very first call waits for the check; after that the cached answer
 * comes back at once and a stale one is re-checked in the background, so no shopper request pays for the probe.
 */
export async function getFeatures(db: Db): Promise<Features> {
  if (!cache) return refresh(db);
  if (Date.now() - cache.at >= TTL_MS) void refresh(db);
  return cache.value;
}

/** Called when a feature query fails at runtime (for example the sync replaced the table): re-check soon. */
export function invalidateFeatures() {
  cache = null;
}
