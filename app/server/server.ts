import { createApp, lakebase, server } from '@databricks/appkit';
import type { Application } from 'express';
import { createLakebaseDb, createPgliteDb } from './db';
import { registerRoutes } from './routes';

// The feature flag the workshop flips in notebook 03. Same code, same SQL: only where Postgres lives changes.
const USE_LAKEBASE = process.env.USE_LAKEBASE === 'true';

// Opening a Lakebase connection costs several round trips plus an OAuth token, so keep idle connections for
// 10 minutes instead of the default 30 seconds: a shopper who pauses between clicks does not pay for a new one.
const lakebasePool = { idleTimeoutMillis: 10 * 60_000 };

function cacheHashedAssets(app: Application) {
  // Vite puts a content hash in every file name under /assets, so browsers may cache those forever.
  app.use('/assets', (_req, res, next) => {
    res.setHeader('Cache-Control', 'public, max-age=31536000, immutable');
    next();
  });
}

await createApp({
  plugins: USE_LAKEBASE ? [server(), lakebase({ pool: lakebasePool })] : [server()],
  async onPluginsReady(appkit) {
    const db = 'lakebase' in appkit ? await createLakebaseDb(appkit.lakebase.pool) : await createPgliteDb();
    appkit.server.extend((app) => {
      cacheHashedAssets(app);
      registerRoutes(app, db);
    });
  },
});
