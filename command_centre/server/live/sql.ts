/**
 * Tile queries live in server/queries/*.sql with {{placeholders}}. The same templating is used by
 * `datacart queries` (demo/tools/src/datacart/querytest.py), so what passes there is exactly what runs here.
 */
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { TILES, type TileName } from '../../shared/frame';
import type { LiveConfig } from './config';

const QUERY_DIR = path.resolve(process.cwd(), 'server', 'queries');

export function loadQueries(): Record<TileName, string> {
  const out = {} as Record<TileName, string>;
  for (const t of TILES) out[t] = readFileSync(path.join(QUERY_DIR, `${t}.sql`), 'utf8');
  return out;
}

export interface Group {
  name: string;
  tiles: TileName[];
  everyMs: number;
}

/** server/queries/groups.json: which tiles share one statement, and how often each statement runs. */
export function loadGroups(): Group[] {
  const raw = JSON.parse(readFileSync(path.join(QUERY_DIR, 'groups.json'), 'utf8')) as Record<
    string,
    { tiles?: TileName[]; every_s?: number } | string
  >;
  return Object.entries(raw)
    .filter(([k, v]) => !k.startsWith('_') && typeof v === 'object')
    .map(([name, v]) => {
      const g = v as { tiles: TileName[]; every_s: number };
      return { name, tiles: g.tiles, everyMs: g.every_s * 1000 };
    });
}

/**
 * One statement for a whole group: each tile's query becomes `SELECT '<tile>' AS tile, to_json(struct(*), ...) AS j`,
 * UNION ALL'd together. Every tile in the group then reads the same Lakebase snapshot, and the per-statement cost of
 * merging Lakebase's most recent changes is paid once instead of once per tile.
 */
export function combine(tiles: TileName[], rendered: Record<TileName, string>): string {
  return tiles
    .map(
      (t) =>
        `SELECT '${t}' AS tile, to_json(struct(*), map('ignoreNullFields', 'false')) AS j FROM (\n${rendered[t].trim().replace(/;\s*$/, '')}\n) q_${t}`
    )
    .join('\nUNION ALL\n');
}

/** UTC offset (seconds) of `timeZone` at `at`, e.g. +39600 for Australia/Sydney in summer. */
export function tzOffsetSeconds(timeZone: string, at = new Date()): number {
  const parts = new Intl.DateTimeFormat('en-US', {
    timeZone,
    hourCycle: 'h23',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  }).formatToParts(at);
  const get = (t: string) => Number(parts.find((p) => p.type === t)?.value);
  const asUtc = Date.UTC(get('year'), get('month') - 1, get('day'), get('hour'), get('minute'), get('second'));
  return Math.round((asUtc - Math.floor(at.getTime() / 1000) * 1000) / 1000);
}

export function templateValues(cfg: LiveConfig, now = new Date()): Record<string, string> {
  const offset = tzOffsetSeconds(cfg.timezone, now);
  const localMs = now.getTime() + offset * 1000;
  const localDate = new Date(localMs).toISOString().slice(0, 10);
  const todayStartUtc = new Date(Math.floor(localMs / 86_400_000) * 86_400_000 - offset * 1000);
  const ts = todayStartUtc.toISOString().replace('T', ' ').slice(0, 19);
  return {
    live: cfg.liveSchema,
    lh: cfg.lakehouseSchema,
    today_start: `TIMESTAMP '${ts}+00:00'`,
    local_date: `DATE '${localDate}'`,
    tz_offset_s: String(offset),
    sim_min: String(cfg.simCustomerMin),
    sim_max: String(cfg.simCustomerMax),
  };
}

export function render(sql: string, values: Record<string, string>): string {
  return sql.replace(/\{\{(\w+)\}\}/g, (m, k: string) => values[k] ?? m);
}
