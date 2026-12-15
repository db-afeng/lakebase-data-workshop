import { createApp, createWorkspaceClient, server } from '@databricks/appkit';
import { loadConfig } from './live/config';
import { LivePoller } from './live/poller';
import { registerRoutes } from './routes';

// DataCart Command Centre: a real-time ops dashboard that runs analytical SQL straight on the storefront's Lakebase tables
// through a Real-Time (Lakehouse//RT) warehouse, joined with lakehouse Delta tables. No pipeline in between.
const cfg = loadConfig();
const poller = new LivePoller(createWorkspaceClient({}), cfg);

await createApp({
  plugins: [server()],
  onPluginsReady(appkit) {
    appkit.server.extend((app) => registerRoutes(app, poller));
    console.log(
      `[live] warehouse ${cfg.warehouseId}, live ${cfg.liveSchema}, lakehouse ${cfg.lakehouseSchema}, tz ${cfg.timezone}`
    );
  },
});
