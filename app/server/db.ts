/**
 * One small database interface, two backends.
 *
 *  - PGlite (default, notebook 01): an in-memory Postgres that runs inside the app process. The app creates the
 *    schema and loads the seed data at startup, and everything is gone when the app restarts.
 *  - Lakebase (USE_LAKEBASE=true, notebook 03): the AppKit lakebase() plugin's connection pool, authenticated as the
 *    app's service principal with short-lived OAuth tokens. The tables already exist (notebook 02 created them), so
 *    the app only checks it can reach them.
 *
 * The routes only ever see `Db`, so the SQL is identical on both backends.
 */
import { readFile } from 'node:fs/promises';
import path from 'node:path';
import type { LakebasePool } from '@databricks/appkit';

export type Row = Record<string, unknown>;

export interface Queryable {
  query<T = Row>(sql: string, params?: unknown[]): Promise<{ rows: T[]; rowCount: number }>;
}

export interface Db extends Queryable {
  /** Runs fn in a transaction: COMMIT if it resolves, ROLLBACK if it throws. */
  transaction<T>(fn: (tx: Queryable) => Promise<T>): Promise<T>;
  readonly kind: 'pglite' | 'lakebase';
}

const DB_DIR = path.resolve(process.cwd(), 'db');

export async function createPgliteDb(): Promise<Db> {
  const { PGlite } = await import('@electric-sql/pglite');
  const pg = await PGlite.create('memory://');
  await pg.exec(await readFile(path.join(DB_DIR, 'schema.sql'), 'utf8'));
  await pg.exec(await readFile(path.join(DB_DIR, 'seed.sql'), 'utf8'));
  console.log('[db] PGlite in-memory database created and seeded');

  // PGlite runs one session, so transactions are serialized through a simple promise chain.
  let chain: Promise<unknown> = Promise.resolve();

  const run = async <T>(
    q: { query: (s: string, p?: unknown[]) => Promise<{ rows: unknown[]; affectedRows?: number }> },
    sql: string,
    params?: unknown[]
  ) => {
    const r = await q.query(sql, params);
    return { rows: r.rows as T[], rowCount: r.affectedRows ?? r.rows.length };
  };

  return {
    kind: 'pglite',
    query: <T>(sql: string, params?: unknown[]) => {
      const next = chain.then(() => run<T>(pg, sql, params));
      chain = next.catch(() => undefined);
      return next;
    },
    transaction: (fn) => {
      const next = chain.then(() =>
        pg.transaction((tx) => fn({ query: <T>(s: string, p?: unknown[]) => run<T>(tx, s, p) }))
      );
      chain = next.catch(() => undefined);
      return next;
    },
  };
}

const WARM_CONNECTIONS = 4;

export async function createLakebaseDb(pool: LakebasePool): Promise<Db> {
  const db: Db = {
    kind: 'lakebase',
    query: async <T>(sql: string, params?: unknown[]) => {
      const r = await pool.query(sql, params as unknown[]);
      return { rows: r.rows as T[], rowCount: r.rowCount ?? r.rows.length };
    },
    transaction: async (fn) => {
      const client = await pool.connect();
      try {
        await client.query('BEGIN');
        const result = await fn({
          query: async <T>(sql: string, params?: unknown[]) => {
            const r = await client.query(sql, params as unknown[]);
            return { rows: r.rows as T[], rowCount: r.rowCount ?? r.rows.length };
          },
        });
        await client.query('COMMIT');
        return result;
      } catch (e) {
        await client.query('ROLLBACK').catch(() => undefined);
        throw e;
      } finally {
        client.release();
      }
    },
  };
  try {
    // Open a few connections now (pages run their queries in parallel), so the first shopper does not wait for them.
    const [{ rows }] = await Promise.all([
      db.query<{ n: number }>('SELECT count(*)::int AS n FROM ecommerce.products'),
      ...Array.from({ length: WARM_CONNECTIONS - 1 }, () => db.query('SELECT 1')),
    ]);
    console.log(`[db] Connected to Lakebase: ${rows[0]?.n ?? 0} products in ecommerce.products`);
  } catch (e) {
    // Do not crash the app: the storefront shows the error, and the notebook tells you how to fix the grants.
    console.error('[db] Connected to Lakebase, but cannot read ecommerce.products yet:', (e as Error).message);
  }
  return db;
}
