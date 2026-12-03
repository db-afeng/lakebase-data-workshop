import { createApp, lakebase, server } from '@databricks/appkit';
import { createLakebaseDb, createPgliteDb } from './db';
import { registerRoutes } from './routes';

// The feature flag the workshop flips in notebook 03. Same code, same SQL: only where Postgres lives changes.
const USE_LAKEBASE = process.env.USE_LAKEBASE === 'true';

await createApp({
  plugins: USE_LAKEBASE ? [server(), lakebase()] : [server()],
  async onPluginsReady(appkit) {
    const db = 'lakebase' in appkit ? await createLakebaseDb(appkit.lakebase.pool) : await createPgliteDb();
    appkit.server.extend((app) => registerRoutes(app, db));
  },
});
