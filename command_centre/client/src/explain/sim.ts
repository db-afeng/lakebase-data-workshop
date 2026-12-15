/**
 * A toy model of the live freshness pipeline for the "LTAP latency explanation" tab. It runs the same arithmetic as
 * the real header (Header.tsx) on simulated events:
 *   orders commit in Lakebase -> the live group runs back to back on the RT warehouse (server/live/poller.ts loop())
 *   -> the result is pushed over SSE -> the browser computes data age and snapshot lag.
 * Time is the "true" clock in ms. The warehouse and app server clocks equal it; Postgres runs `drift` ms ahead.
 */
import { ago } from '@/lib/format';

export interface SimParams {
  rate: number; // orders per second
  interval: number; // every_s of the live group, ms
  query: number; // median RT round trip, ms
  stale: number; // how far behind the data the query reads, ms (0 = a live read)
  drift: number; // Postgres clock offset vs the other clocks, ms
  speed: number; // playback speed
}

interface Order {
  c: number; // true commit time
  flag?: boolean; // the order the viewer placed
}

export interface Query {
  start: number; // = snapshot_ms on the warehouse clock
  end: number; // result back at the app server
  arrive: number; // SSE frame lands in the browser
  newestTrue: number | null; // newest visible order, true time
  newestPg: number | null; // ... as created_at on the Postgres clock = newest_order_ms
}

export interface Followed {
  c: number;
  seenAt?: number;
  arriveAt?: number;
}

const expRand = (perMs: number) => -Math.log(1 - Math.random()) / perMs;

export class Sim {
  t = 0;
  orders: Order[] = [];
  queries: Query[] = [];
  hist: { t: number; age: number; lag: number }[] = [];
  followed: Followed | null = null;
  private nextOrder = 0;
  private nextQuery = 0;
  private lastSample = 0;

  p: SimParams;

  constructor(p: SimParams) {
    this.p = p;
  }

  private lastVisible(cut: number): Order | null {
    let lo = 0;
    let hi = this.orders.length - 1;
    let ans = -1;
    while (lo <= hi) {
      const m = (lo + hi) >> 1;
      if (this.orders[m].c <= cut) {
        ans = m;
        lo = m + 1;
      } else hi = m - 1;
    }
    return ans >= 0 ? this.orders[ans] : null;
  }

  advance(dt: number) {
    const target = this.t + dt;
    while (this.t < target) {
      const s = Math.min(target, this.t + 10);
      while (this.nextOrder <= s) {
        this.orders.push({ c: this.nextOrder });
        this.nextOrder += expRand(this.p.rate / 1000);
      }
      while (this.nextQuery <= s) {
        const start = this.nextQuery;
        const dur = this.p.query * (0.85 + Math.random() * 0.3);
        const vis = this.lastVisible(start - this.p.stale);
        const q: Query = {
          start,
          end: start + dur,
          arrive: start + dur + 35 + Math.random() * 15, // 25 ms coalesce + network
          newestTrue: vis ? vis.c : null,
          newestPg: vis ? vis.c + this.p.drift : null,
        };
        const f = this.followed;
        if (f && f.seenAt === undefined && vis && vis.c >= f.c) {
          f.seenAt = q.end;
          f.arriveAt = q.arrive;
        }
        this.queries.push(q);
        // loop(): run, then sleep(max(0, every - elapsed))
        this.nextQuery = start + Math.max(dur, this.p.interval);
      }
      this.t = s;
      if (this.t - this.lastSample >= 50) {
        this.lastSample = this.t;
        const cur = this.current();
        if (cur?.newestPg != null) {
          this.hist.push({ t: this.t, age: this.t - cur.newestPg, lag: cur.start - cur.newestPg });
        }
      }
    }
    if (this.orders.length > 4000) this.orders = this.orders.filter((o) => o.c > this.t - 12_000 || o.flag);
    this.queries = this.queries.filter((q) => q.arrive > this.t - 25_000);
    this.hist = this.hist.filter((h) => h.t > this.t - 20_000);
  }

  /** The frame on screen: the latest query whose result has landed. */
  current(): Query | null {
    for (let i = this.queries.length - 1; i >= 0; i--) {
      const q = this.queries[i];
      if (q.arrive <= this.t && q.newestPg != null) return q;
    }
    return null;
  }

  placeOrder() {
    const c = this.t;
    this.orders.push({ c, flag: true });
    this.orders.sort((a, b) => a.c - b.c);
    this.followed = { c };
  }
}

/** Same thresholds as the header's freshness meter. */
export const ageTone = (age: number) =>
  age < 2500 ? 'var(--lakebase-ink)' : age < 6000 ? 'var(--warn-ink)' : 'var(--live-ink)';

// ---- SVG renderers (strings, written into the <svg> each animation frame; the loop never touches React state) ----

const MUTED = 'var(--muted-foreground)';
const MONO = 'ui-monospace,Menlo,monospace';

export function timelineSvg(sim: Sim): string {
  const W = 7000;
  const X0 = 120;
  const X1 = 990;
  const { t } = sim;
  const lo = t - W;
  const xs = (tt: number) => X0 + ((tt - lo) / W) * (X1 - X0);
  const LANE = { pg: 60, rt: 125, app: 185 };
  const f = sim.current();
  let s = '';

  const lanes: [string, number, string][] = [
    ['Lakebase', LANE.pg, 'var(--lakebase-ink)'],
    ['RT warehouse', LANE.rt, 'var(--x-rt)'],
    ['App → browser', LANE.app, 'var(--x-app)'],
  ];
  for (const [n, y, c] of lanes) {
    s += `<text x="0" y="${y + 4}" font-size="13" font-weight="600" fill="${c}">${n}</text>
      <line x1="${X0}" x2="${X1}" y1="${y}" y2="${y}" stroke="${c}" stroke-opacity=".25" stroke-width="2"/>`;
  }
  for (let k = Math.ceil(lo / 1000) * 1000; k <= t; k += 1000) {
    const x = xs(k);
    s += `<line x1="${x}" x2="${x}" y1="30" y2="210" stroke="currentColor" stroke-opacity=".07"/>
      <text x="${x}" y="24" font-size="10.5" fill="${MUTED}" text-anchor="middle">−${((t - k) / 1000).toFixed(0)} s</text>`;
  }

  for (const q of sim.queries) {
    if (q.arrive < lo || q.start > t) continue;
    const a = xs(Math.max(lo, q.start));
    const b = xs(Math.min(t, q.end));
    const cur = q === f;
    s += `<rect x="${a}" y="${LANE.rt - 9}" width="${Math.max(1, b - a)}" height="18" rx="3" fill="var(--x-rt)" opacity="${cur ? 1 : 0.4}"/>`;
    if (q.start >= lo) {
      s += `<path d="M${xs(q.start)} ${LANE.rt + 9} l-5 9 h10z" fill="var(--x-rt)" opacity="${cur ? 1 : 0.5}"/>`;
    }
    if (q.end <= t) {
      const xe = xs(q.end);
      s += `<line x1="${xe}" y1="${LANE.rt + 9}" x2="${xe}" y2="${LANE.app}" stroke="var(--x-app)" stroke-opacity=".5"/>`;
      if (q.arrive <= t) {
        s += `<circle cx="${xs(q.arrive)}" cy="${LANE.app}" r="${cur ? 6 : 4}" fill="var(--x-app)" opacity="${cur ? 1 : 0.55}"/>`;
      }
    }
  }

  for (const o of sim.orders) {
    if (o.c < lo || o.c > t) continue;
    const x = xs(o.c);
    let st: string;
    if (f?.newestTrue != null && o.c <= f.newestTrue) st = 'fill="var(--lakebase)"';
    else if (f && o.c <= f.start) st = 'fill="var(--card)" stroke="var(--live)" stroke-width="1.6"';
    else st = 'fill="var(--card)" stroke="var(--ly)" stroke-width="1.4"';
    const jitter = (Math.floor(o.c * 7919) % 17) - 8;
    s += `<circle cx="${x}" cy="${LANE.pg + jitter * 1.4}" r="${o.flag ? 7 : 3.6}" ${st}/>`;
    if (o.flag) {
      s += `<text x="${x}" y="${LANE.pg - 18}" text-anchor="middle" font-size="11" font-weight="700" fill="var(--live-ink)">your order</text>`;
    }
  }

  if (f?.newestTrue != null && f.newestPg != null) {
    const xn = xs(Math.max(lo, f.newestTrue));
    const xsn = xs(Math.max(lo, f.start));
    const offL = f.newestTrue < lo;
    const lag = f.start - f.newestPg;
    const age = t - f.newestPg;
    const tone = ageTone(age);
    const right = Math.max(xn, xsn);
    const left = Math.min(xn, xsn);
    const flip = right > 800;
    s += `<line x1="${xn}" x2="${xn}" y1="${LANE.pg - 22}" y2="282" stroke="var(--lakebase-ink)" stroke-dasharray="4 3" stroke-width="1.5"/>
      <line x1="${xsn}" x2="${xsn}" y1="${LANE.rt - 14}" y2="248" stroke="var(--x-rt)" stroke-dasharray="4 3" stroke-width="1.5"/>
      <line x1="${X1}" x2="${X1}" y1="30" y2="282" stroke="var(--foreground)" stroke-width="1.5"/>
      <text x="${X1 - 4}" y="40" text-anchor="end" font-size="11" font-weight="600" fill="var(--foreground)">now</text>
      <path d="M${left} 236 V242 H${right} V236" fill="none" stroke="var(--lakebase-ink)" stroke-width="2.5"/>
      <text x="${flip ? left - 6 : right + 6}" text-anchor="${flip ? 'end' : 'start'}" y="246" font-size="12.5" font-weight="700" fill="var(--lakebase-ink)">snapshot lag ${
        lag < 0 ? `(raw ${Math.round(lag)} ms → 0)` : ago(lag)
      }</text>
      <path d="M${xn} 270 V276 H${X1} V270" fill="none" stroke="${tone}" stroke-width="2.5"/>
      <text x="${(xn + X1) / 2}" y="294" text-anchor="middle" font-size="12.5" font-weight="700" fill="${tone}">data age ${ago(age)}${
        offL ? ' (newest order is off-screen ←)' : ''
      }</text>
      <text x="${xn}" y="${LANE.pg - 26}" text-anchor="middle" font-size="10.5" font-family="${MONO}" fill="var(--lakebase-ink)">newest_order_ms</text>
      <text x="${xsn}" y="${LANE.rt - 18}" text-anchor="middle" font-size="10.5" font-family="${MONO}" fill="var(--x-rt)">snapshot_ms</text>`;
  }
  return s;
}

export function sawSvg(sim: Sim): string {
  const L = 60;
  const R = 990;
  const T = 14;
  const B = 230;
  const { t, hist } = sim;
  const t0 = t - 20_000;
  const maxV = Math.max(3000, ...hist.map((h) => h.age)) * 1.1;
  const xv = (tt: number) => L + ((tt - t0) / 20_000) * (R - L);
  const yv = (v: number) => B - (Math.max(0, v) / maxV) * (B - T);
  let s = '';
  const stepY = maxV > 12_000 ? 5000 : maxV > 6000 ? 2000 : 1000;
  for (let v = 0; v <= maxV; v += stepY) {
    s += `<line x1="${L}" x2="${R}" y1="${yv(v)}" y2="${yv(v)}" stroke="currentColor" stroke-opacity=".07"/>
      <text x="${L - 8}" y="${yv(v) + 4}" text-anchor="end" font-size="11" fill="${MUTED}">${v / 1000} s</text>`;
  }
  for (const th of [2500, 6000]) {
    if (th < maxV) {
      s += `<line x1="${L}" x2="${R}" y1="${yv(th)}" y2="${yv(th)}" stroke="var(--ly)" stroke-dasharray="6 4"/>
        <text x="${R}" y="${yv(th) - 4}" text-anchor="end" font-size="11" fill="${MUTED}">${th / 1000} s</text>`;
    }
  }
  for (let k = Math.ceil(t0 / 5000) * 5000; k <= t; k += 5000) {
    s += `<text x="${xv(k)}" y="${B + 18}" text-anchor="middle" font-size="11" fill="${MUTED}">−${Math.round((t - k) / 1000)} s</text>`;
  }
  if (hist.length > 1) {
    const pa = hist.map((h) => `${xv(h.t).toFixed(1)},${yv(h.age).toFixed(1)}`).join(' ');
    const pl = hist.map((h) => `${xv(h.t).toFixed(1)},${yv(h.lag).toFixed(1)}`).join(' ');
    s += `<polyline points="${pa}" fill="none" stroke="var(--warn)" stroke-width="2.2" stroke-linejoin="round"/>
      <polyline points="${pl}" fill="none" stroke="var(--lakebase)" stroke-width="2" stroke-linejoin="round"/>`;
    const recent = hist.filter((h) => h.t > t - 10_000);
    if (recent.length > 10) {
      const ages = recent.map((h) => h.age);
      s += `<text x="${L + 8}" y="${T + 14}" font-size="12" fill="var(--foreground)">last 10 s: low point <tspan font-weight="700">${ago(
        Math.min(...ages)
      )}</tspan> · high point <tspan font-weight="700">${ago(Math.max(...ages))}</tspan></text>`;
    }
  }
  return s;
}
