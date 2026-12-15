/** Wire format between the dashboard server's shared poller and every browser (one SSE stream per viewer). */

export type Cell = string | number | boolean | null;
export type Row = Record<string, Cell>;

export const TILES = [
  'pulse',
  'live_series',
  'feed',
  'storefront_orders',
  'categories',
  'campaigns',
  'segments',
  'stockout',
  'trend',
] as const;
export type TileName = (typeof TILES)[number];

export interface TileResult {
  rows: Row[];
  /** Wall-clock time of the Statement Execution round trip, ms. */
  ms: number;
  /** Server time the result arrived (epoch ms). */
  at: number;
  /** Set when the latest run failed; rows are then the last good result. */
  error: string | null;
}

export interface Freshness {
  /** RT query snapshot time (current_timestamp() inside the pulse query), epoch ms. */
  snapshotMs: number | null;
  /** created_at of the newest order that snapshot saw, epoch ms. */
  newestOrderMs: number | null;
  /** p50 of pulse query round trips over the last 30 ticks. */
  pulseP50Ms: number | null;
  /** p50 over every tile query in the last 30 s. */
  allP50Ms: number | null;
  /** Queries run in the last 60 s (all viewers share them). */
  queriesPerMin: number;
}

export interface Meta {
  liveSchema: string;
  lakehouseSchema: string;
  timezone: string;
  warehouseId: string;
  warehouseName: string | null;
  storefrontApp: string | null;
  appName: string | null;
  simCustomers: [number, number];
  cadence: Record<TileName, number>;
}

export interface Frame {
  seq: number;
  sentAt: number;
  status: 'starting' | 'live' | 'error';
  message: string | null;
  warehouseState: string | null;
  /** Only the tiles refreshed since the previous frame (the client keeps the rest). */
  tiles: Partial<Record<TileName, TileResult>>;
  freshness: Freshness;
  meta: Meta;
  viewers: number;
}
