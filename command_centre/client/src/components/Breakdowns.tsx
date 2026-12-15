import { Flame } from 'lucide-react';
import type { TileResult } from '../../../shared/frame';
import { growth, num, pct, signedPct, str, usdCompact } from '@/lib/format';
import { TierBadge } from './Orders';
import { Source, Tile } from './Tile';

/** Revenue and gross margin by category (live order lines x ERP standard cost), with growth vs last year. */
export function Categories({ result }: { result: TileResult | undefined }) {
  const rows = result?.rows ?? [];
  const max = Math.max(...rows.map((r) => num(r.revenue)), 1);
  return (
    <Tile
      tile="categories"
      className="h-full"
      title="Revenue and margin by category, last 60 min"
      sources={
        <>
          <Source kind="lakebase" label="order_items" />
          <Source kind="delta" label="ERP costs" />
          <Source kind="delta" label="sales history" />
        </>
      }
      result={result}
    >
      <div className="space-y-3">
        {rows.map((r) => {
          const g = growth(num(r.revenue), num(r.ly_revenue));
          return (
            <div key={str(r.category)} className="text-sm">
              <div className="flex flex-wrap items-baseline justify-between gap-x-3">
                <span className="font-medium">{str(r.category)}</span>
                <span className="whitespace-nowrap tabular-nums">
                  {usdCompact(num(r.revenue))}
                  <span className="ml-2 text-muted-foreground">margin {pct(num(r.margin_pct))}</span>
                  {g !== null && (
                    <span className={`ml-2 font-medium ${g >= 0 ? 'text-lakebase-ink' : 'text-live-ink'}`}>
                      {signedPct(g)}
                    </span>
                  )}
                </span>
              </div>
              <div className="mt-1 h-2 rounded-sm bg-muted">
                <div className="bar h-2 rounded-sm bg-delta" style={{ width: `${(num(r.revenue) / max) * 100}%` }}>
                  <div
                    className="bar h-2 rounded-sm bg-lakebase"
                    style={{ width: `${Math.max(0, num(r.margin_pct)) * 100}%` }}
                    title="gross margin share"
                  />
                </div>
              </div>
            </div>
          );
        })}
      </div>
    </Tile>
  );
}

/** Attributed revenue in the last hour (live) over an hour of each campaign's budget (ad-platform extract). */
export function Campaigns({ result }: { result: TileResult | undefined }) {
  const rows = (result?.rows ?? []).filter((r) => r.always_on || num(r.orders) > 0);
  const max = Math.max(...rows.map((r) => Math.max(num(r.roas), num(r.target_roas))), 1);
  return (
    <Tile
      tile="campaigns"
      className="h-full"
      title="Return on ad spend, last 60 min"
      sources={
        <>
          <Source kind="lakebase" label="orders.campaign_id" />
          <Source kind="delta" label="ad platform budgets" />
        </>
      }
      result={result}
    >
      <div className="space-y-2.5">
        {rows.map((r) => {
          const roas = num(r.roas);
          const target = num(r.target_roas);
          const hot = num(r.orders_5m) > 0 && !r.always_on;
          const under = roas < target * 0.8;
          return (
            <div key={str(r.campaign_id)} className={`text-sm ${hot ? '-mx-2 rounded-md bg-live/10 px-2 py-1.5' : ''}`}>
              <div className="flex items-baseline justify-between gap-2">
                <span className="min-w-0 truncate">
                  {hot && <Flame className="mr-1 inline h-4 w-4 align-[-3px] text-live-ink" />}
                  <span className="font-medium">{str(r.campaign_name)}</span>
                  <span className="ml-1.5 text-xs text-muted-foreground">{str(r.channel)}</span>
                </span>
                <span className="shrink-0 tabular-nums">
                  <span className={`font-semibold ${under ? 'text-live-ink' : 'text-lakebase-ink'}`}>
                    {roas.toFixed(1)}×
                  </span>
                  <span className="ml-1.5 text-muted-foreground">{usdCompact(num(r.revenue))}</span>
                </span>
              </div>
              <div className="relative mt-1 h-1.5 rounded-sm bg-muted">
                <div
                  className={`bar h-1.5 rounded-sm ${under ? 'bg-live' : 'bg-lakebase'}`}
                  style={{ width: `${Math.min(100, (roas / max) * 100)}%` }}
                />
                <div
                  className="absolute -top-1 h-3.5 w-0.5 bg-foreground/60"
                  style={{ left: `${(target / max) * 100}%` }}
                  title={`target ${target}×`}
                />
              </div>
            </div>
          );
        })}
      </div>
    </Tile>
  );
}

const TIERS = ['Platinum', 'Gold', 'Silver', 'Bronze', 'Not in CRM'];

/** Who is buying right now: live orders by CRM loyalty tier and region. */
export function Segments({ result }: { result: TileResult | undefined }) {
  const rows = result?.rows ?? [];
  const regions = [...new Set(rows.map((r) => str(r.region)))].filter((r) => r !== 'Unknown').sort();
  const cell = (tier: string, region: string) => rows.find((r) => str(r.tier) === tier && str(r.region) === region);
  const tierTotal = (tier: string) => rows.filter((r) => str(r.tier) === tier).reduce((s, r) => s + num(r.revenue), 0);
  const total = rows.reduce((s, r) => s + num(r.revenue), 0) || 1;
  const max = Math.max(...rows.map((r) => num(r.revenue)), 1);
  const short = (r: string) =>
    ({
      'North America': 'N. America',
      'Latin America': 'LatAm',
      'Middle East & Africa': 'MEA',
      'Asia Pacific': 'APAC',
    })[r] ?? r;
  return (
    <Tile
      tile="segments"
      className="h-full"
      title="Revenue by loyalty tier × region, last 60 min"
      sources={
        <>
          <Source kind="lakebase" label="orders" />
          <Source kind="delta" label="CRM customers" />
        </>
      }
      result={result}
    >
      <table className="w-full table-fixed text-sm">
        <thead>
          <tr className="text-xs text-muted-foreground">
            <th className="w-[100px] text-left font-normal" />
            {regions.map((r) => (
              <th key={r} className="pb-1.5 text-center font-normal">
                {short(r)}
              </th>
            ))}
            <th className="w-[56px] pb-1.5 text-right font-normal">Share</th>
          </tr>
        </thead>
        <tbody>
          {TIERS.filter((t) => tierTotal(t) > 0).map((t) => (
            <tr key={t}>
              <td className="py-0.5">
                <TierBadge tier={t} />
              </td>
              {regions.map((rg) => {
                const v = num(cell(t, rg)?.revenue);
                const a = v / max;
                return (
                  <td key={rg} className="p-0.5">
                    <div
                      className="rounded-sm py-1.5 text-center tabular-nums transition-colors duration-700"
                      style={{
                        background: `color-mix(in srgb, var(--delta) ${Math.round(8 + a * 80)}%, transparent)`,
                        color: a > 0.55 ? 'var(--card)' : undefined,
                      }}
                    >
                      {v ? usdCompact(v) : '–'}
                    </div>
                  </td>
                );
              })}
              <td className="text-right font-medium tabular-nums">{pct(tierTotal(t) / total, 0)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </Tile>
  );
}
