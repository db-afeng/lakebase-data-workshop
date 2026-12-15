/** Runtime configuration, all from the app's environment (sent by notebook 05 with each deployment; see app.yaml). */

function required(name: string): string {
  const v = process.env[name];
  if (!v) throw new Error(`Missing environment variable ${name} (set it in .env for local development)`);
  return v;
}

export interface LiveConfig {
  warehouseId: string;
  liveSchema: string; // <lakebase catalog>.<postgres schema>
  lakehouseSchema: string; // <catalog>.<lakehouse schema>
  timezone: string; // business day for "today" and last-year comparisons
  // Simulated customers (traffic notebook) have ids in [simCustomerMin, simCustomerMax]; anyone else is a real shopper
  simCustomerMin: number;
  simCustomerMax: number;
  storefrontApp: string | null;
  idleStopMs: number; // keep polling this long after the last viewer leaves
}

export function loadConfig(): LiveConfig {
  const catalog = required('LAKEHOUSE_CATALOG');
  return {
    warehouseId: required('RT_WAREHOUSE_ID'),
    liveSchema: `${required('LAKEBASE_CATALOG')}.${process.env.LAKEBASE_SCHEMA || 'ecommerce'}`,
    lakehouseSchema: `${catalog}.${process.env.LAKEHOUSE_SCHEMA || 'datacart_lakehouse'}`,
    timezone: process.env.DEMO_TIMEZONE || 'UTC',
    simCustomerMin: Number(process.env.SIM_CUSTOMER_MIN || 1000001),
    simCustomerMax: Number(process.env.SIM_CUSTOMER_MAX || 1050000),
    storefrontApp: process.env.STOREFRONT_APP || null,
    idleStopMs: Number(process.env.IDLE_STOP_MS || 60000),
  };
}
