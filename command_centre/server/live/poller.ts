/**
 * One shared poller for every viewer. Tiles are grouped (server/queries/groups.json) and each group runs as a single
 * statement on the Real-Time warehouse, on its own cadence. Results are coalesced into small SSE frames that carry
 * only what changed. Ten viewers cost the same queries as one, and the poller idles when nobody is watching.
 */
import type { Response } from 'express';
import type { WorkspaceClient } from '@databricks/appkit';
import { type Frame, type Meta, type Row, type TileName, type TileResult } from '../../shared/frame';
import type { LiveConfig } from './config';
import { runStatement } from './rt';
import { combine, loadGroups, loadQueries, render, templateValues, type Group } from './sql';

const HEARTBEAT_MS = 15_000;

const median = (xs: number[]) => {
  if (xs.length === 0) return null;
  const s = [...xs].sort((a, b) => a - b);
  return s[Math.floor(s.length / 2)];
};

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

/**
 * A tile's ORDER BY doesn't survive being wrapped in a subquery and UNION ALL'd with the rest of its group (row order
 * comes back however the warehouse's tasks finish), so re-apply each order here. The second key breaks ties, so equal
 * values can't swap places between refreshes.
 */
const desc = (k: string) => (a: Row, b: Row) => Number(b[k]) - Number(a[k]);
const byName = (k: string) => (a: Row, b: Row) => String(a[k]).localeCompare(String(b[k]));
const then =
  (...cmps: ((a: Row, b: Row) => number)[]) =>
  (a: Row, b: Row) => {
    for (const c of cmps) {
      const d = c(a, b);
      if (d) return d;
    }
    return 0;
  };
const ROW_ORDER: Partial<Record<TileName, (a: Row, b: Row) => number>> = {
  feed: then(desc('created_ms'), desc('id')),
  categories: then(desc('revenue'), byName('category')),
  campaigns: then(desc('roas'), byName('campaign_id')),
};

export class LivePoller {
  private readonly queries = loadQueries();
  private readonly groups = loadGroups();
  private readonly clients = new Set<Response>();
  private readonly latest: Partial<Record<TileName, TileResult>> = {};
  private dirty: Partial<Record<TileName, TileResult>> = {};
  private flushTimer: NodeJS.Timeout | null = null;
  private heartbeat: NodeJS.Timeout | null = null;
  private running = false;
  private seq = 0;
  private lastViewerAt = 0;
  private status: Frame['status'] = 'starting';
  private message: string | null = 'Connecting to the Real-Time warehouse…';
  private warehouseState: string | null = null;
  private warehouseName: string | null = null;
  private liveMs: number[] = [];
  private allMs: { at: number; ms: number }[] = [];
  private snapshotMs: number | null = null;
  private newestOrderMs: number | null = null;
  private firstSeen = new Map<number, number | null>();
  private storefrontPrimed = false;

  constructor(
    private readonly wc: WorkspaceClient,
    private readonly cfg: LiveConfig
  ) {}

  meta(): Meta {
    const cadence = {} as Record<TileName, number>;
    for (const g of this.groups) for (const t of g.tiles) cadence[t] = g.everyMs / 1000;
    return {
      liveSchema: this.cfg.liveSchema,
      lakehouseSchema: this.cfg.lakehouseSchema,
      timezone: this.cfg.timezone,
      warehouseId: this.cfg.warehouseId,
      warehouseName: this.warehouseName,
      storefrontApp: this.cfg.storefrontApp,
      appName: process.env.DATABRICKS_APP_NAME || null,
      simCustomers: [this.cfg.simCustomerMin, this.cfg.simCustomerMax],
      cadence,
    };
  }

  /** The SQL each tile runs right now (placeholders filled in), for the dashboard's "Show SQL" view. */
  renderedQueries(): Record<string, string> {
    const values = templateValues(this.cfg);
    const out: Record<string, string> = {};
    for (const g of this.groups) {
      const others = g.tiles.length > 1 ? `-- Runs in one statement (UNION ALL) with: ${g.tiles.join(', ')}\n` : '';
      for (const t of g.tiles) out[t] = others + render(this.queries[t], values).trim();
    }
    return out;
  }

  addClient(res: Response) {
    this.clients.add(res);
    this.lastViewerAt = Date.now();
    this.write(res, this.frame({ ...this.latest }));
    this.start();
  }

  removeClient(res: Response) {
    this.clients.delete(res);
    this.lastViewerAt = Date.now();
  }

  snapshot(): Frame {
    return this.frame({ ...this.latest });
  }

  private wanted(): boolean {
    return this.clients.size > 0 || Date.now() - this.lastViewerAt < this.cfg.idleStopMs;
  }

  private start() {
    if (this.running) return;
    this.running = true;
    void this.refreshWarehouse();
    let beats = 0;
    this.heartbeat = setInterval(() => {
      for (const c of this.clients) c.write(': keep-alive\n\n');
      void this.refreshWarehouse();
      if (++beats % 4 === 0) {
        const f = this.frame({}).freshness;
        console.log(
          `[live] viewers=${this.clients.size} live p50=${Math.round(f.pulseP50Ms ?? 0)} ms, all p50=${Math.round(
            f.allP50Ms ?? 0
          )} ms, ${f.queriesPerMin} statements/min, data age at snapshot=${
            f.snapshotMs && f.newestOrderMs ? f.snapshotMs - f.newestOrderMs : '-'
          } ms`
        );
      }
    }, HEARTBEAT_MS);
    for (const g of this.groups) void this.loop(g);
  }

  private stopIfIdle(): boolean {
    if (this.wanted()) return false;
    if (this.running) {
      this.running = false;
      if (this.heartbeat) clearInterval(this.heartbeat);
      this.heartbeat = null;
      console.log('[live] no viewers: poller idle');
    }
    return true;
  }

  /** Run one group's statement back to back, at most once per `everyMs`. */
  private async loop(g: Group) {
    while (this.running) {
      if (this.stopIfIdle()) return;
      // Until the warehouse has answered once, only the live group runs (it also wakes a stopped warehouse).
      if (this.status !== 'live' && g.name !== this.groups[0].name) {
        await sleep(500);
        continue;
      }
      const t0 = Date.now();
      await this.run(g);
      await sleep(Math.max(0, g.everyMs - (Date.now() - t0)));
    }
  }

  private async refreshWarehouse() {
    try {
      const wh = await this.wc.warehouses.get({ id: this.cfg.warehouseId });
      this.warehouseState = wh.state ?? null;
      this.warehouseName = wh.name ?? null;
    } catch {
      // CAN_USE may not allow GET on every workspace; the query results are the real health signal.
    }
  }

  private async run(g: Group) {
    const values = templateValues(this.cfg);
    const rendered = {} as Record<TileName, string>;
    for (const t of g.tiles) rendered[t] = render(this.queries[t], values);
    const timeout = this.status === 'live' ? 60_000 : 300_000;
    const r = await runStatement(this.wc, this.cfg.warehouseId, combine(g.tiles, rendered), timeout);
    const now = Date.now();
    this.allMs.push({ at: now, ms: r.ms });
    this.allMs = this.allMs.filter((x) => now - x.at < 60_000);
    if (r.error) {
      console.error(`[live] ${g.name} failed in ${Math.round(r.ms)} ms: ${r.error}`);
      for (const t of g.tiles) {
        const prev = this.latest[t];
        this.update(t, { rows: prev?.rows ?? [], ms: r.ms, at: prev?.at ?? now, error: r.error });
      }
      if (g.name === this.groups[0].name && this.status !== 'live') {
        this.status = 'error';
        this.message = r.error;
      }
      return;
    }
    const byTile = new Map<TileName, Row[]>(g.tiles.map((t) => [t, []]));
    for (const row of r.rows) {
      const tile = row.tile as TileName;
      byTile.get(tile)?.push(JSON.parse(String(row.j)) as Row);
    }
    if (g.name === this.groups[0].name) {
      this.status = 'live';
      this.message = null;
      this.liveMs = [...this.liveMs.slice(-29), r.ms];
    }
    for (const [tile, rowsIn] of byTile) {
      let rows = rowsIn;
      if (tile === 'pulse') {
        const p = rows[0] ?? {};
        this.snapshotMs = typeof p.snapshot_ms === 'number' ? p.snapshot_ms : null;
        this.newestOrderMs = typeof p.newest_order_ms === 'number' ? p.newest_order_ms : null;
      }
      if (tile === 'storefront_orders') {
        // How long after checkout did this order first reach the app server? (commit -> RT snapshot -> result)
        // Orders that already existed when the poller started get no number: we didn't see them arrive.
        const primed = this.storefrontPrimed;
        rows = rows
          .map((row) => {
            const id = Number(row.id);
            if (!this.firstSeen.has(id)) this.firstSeen.set(id, primed ? now : null);
            const seen = this.firstSeen.get(id) ?? null;
            const out: Row = { ...row, seen_after_ms: seen === null ? null : seen - Number(row.created_ms) };
            return out;
          })
          .sort((a, b) => Number(b.created_ms) - Number(a.created_ms));
        this.storefrontPrimed = true;
        if (this.firstSeen.size > 500) this.firstSeen = new Map([...this.firstSeen].slice(-200));
      }
      const order = ROW_ORDER[tile];
      if (order) rows = rows.sort(order);
      this.update(tile, { rows, ms: r.ms, at: now, error: null });
    }
  }

  private update(tile: TileName, result: TileResult) {
    this.latest[tile] = result;
    this.dirty[tile] = result;
    if (!this.flushTimer) {
      // Coalesce results that land within a few ms of each other into one frame.
      this.flushTimer = setTimeout(() => {
        this.flushTimer = null;
        const tiles = this.dirty;
        this.dirty = {};
        this.broadcast(this.frame(tiles));
      }, 25);
    }
  }

  private frame(tiles: Partial<Record<TileName, TileResult>>): Frame {
    const now = Date.now();
    return {
      seq: ++this.seq,
      sentAt: now,
      status: this.status,
      message: this.message,
      warehouseState: this.warehouseState,
      tiles,
      freshness: {
        snapshotMs: this.snapshotMs,
        newestOrderMs: this.newestOrderMs,
        pulseP50Ms: median(this.liveMs),
        allP50Ms: median(this.allMs.filter((x) => now - x.at < 30_000).map((x) => x.ms)),
        queriesPerMin: this.allMs.length,
      },
      meta: this.meta(),
      viewers: this.clients.size,
    };
  }

  private write(res: Response, frame: Frame) {
    res.write(`data: ${JSON.stringify(frame)}\n\n`);
  }

  private broadcast(frame: Frame) {
    for (const c of this.clients) this.write(c, frame);
  }
}
