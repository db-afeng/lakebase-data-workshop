import { ShoppingBag } from 'lucide-react';
import type { Row, TileResult } from '../../../shared/frame';
import { ago, clock, count, first, num, str, usdCents } from '@/lib/format';
import { useNow } from '@/lib/live';
import { Source, Tile } from './Tile';

const STAGES = [
  { key: 'f_pending', label: 'Pending', color: 'bg-ly' },
  { key: 'f_confirmed', label: 'Confirmed', color: 'bg-delta' },
  { key: 'f_shipped', label: 'Shipped', color: 'bg-navy dark:bg-delta/70' },
  { key: 'f_delivered', label: 'Delivered', color: 'bg-lakebase' },
  { key: 'f_cancelled', label: 'Cancelled', color: 'bg-live' },
] as const;

/** Order statuses are updated in place (UPDATE ... SET status), so this is current state, not an event log. */
export function Pipeline({ pulse }: { pulse: TileResult | undefined }) {
  const p = first(pulse?.rows);
  const total = STAGES.reduce((s, st) => s + num(p[st.key]), 0) || 1;
  return (
    <Tile
      tile="pulse"
      title="Fulfilment, orders from the last 10 min"
      sources={<Source kind="lakebase" label="orders.status (updated in place)" />}
      result={pulse}
    >
      <div className="space-y-2">
        {STAGES.map((st) => {
          const v = num(p[st.key]);
          return (
            <div key={st.key} className="grid grid-cols-[84px_1fr_56px] items-center gap-3 text-sm">
              <span className="text-muted-foreground">{st.label}</span>
              <div className="h-2.5 rounded-sm bg-muted">
                <div className={`bar h-2.5 rounded-sm ${st.color}`} style={{ width: `${(v / total) * 100}%` }} />
              </div>
              <span className="text-right font-medium tabular-nums">{count(v)}</span>
            </div>
          );
        })}
      </div>
    </Tile>
  );
}

/** Orders placed by real people in the storefront app, with how quickly each one reached this dashboard. */
export function StorefrontOrders({ result, me }: { result: TileResult | undefined; me: string | null }) {
  const now = useNow(250);
  const rows = result?.rows ?? [];
  return (
    <Tile
      tile="storefront_orders"
      className="flex-1"
      title="From the storefront app, last 30 min"
      sources={<Source kind="lakebase" label="orders · customers" />}
      result={result}
    >
      {rows.length === 0 ? (
        <div className="flex items-center gap-2 py-2 text-sm text-muted-foreground">
          <ShoppingBag className="h-4 w-4" /> Place an order in the storefront and watch it appear here.
        </div>
      ) : (
        <ul className="divide-y">
          {rows.slice(0, 4).map((r: Row) => {
            const mine = me !== null && str(r.email) === me;
            return (
              <li
                key={num(r.id)}
                className={`row-in py-2 text-sm first:pt-0 last:pb-0 ${mine ? '-mx-2 rounded-md bg-live/10 px-2 first:pt-2 last:pb-2' : ''}`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="min-w-0 truncate">
                    <span className="font-semibold tabular-nums">#{num(r.id)}</span> {str(r.customer)}
                    {mine && <span className="ml-1.5 text-xs font-semibold text-live-ink">You</span>}
                  </span>
                  <span className="shrink-0 font-medium tabular-nums">{usdCents(num(r.total))}</span>
                </div>
                <div className="mt-0.5 flex items-center justify-between gap-2 text-xs text-muted-foreground">
                  <span>
                    {str(r.status)} · {ago(now - num(r.created_ms))} ago
                    {r.campaign_id ? ` · ${str(r.campaign_id)}` : ''}
                  </span>
                  {r.seen_after_ms == null ? (
                    <span>Already here when the dashboard started</span>
                  ) : (
                    <span
                      className="font-medium text-lakebase-ink"
                      title="checkout commit → first seen by this dashboard"
                    >
                      On screen {ago(num(r.seen_after_ms))} after checkout
                    </span>
                  )}
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </Tile>
  );
}

// Soft tints, not solid fills: these repeat on every row of a dense table.
const TIER_STYLE: Record<string, string> = {
  Platinum: 'bg-navy/12 text-navy dark:bg-white/15 dark:text-white',
  Gold: 'bg-amber-500/15 text-amber-800 dark:bg-amber-400/15 dark:text-amber-300',
  Silver: 'bg-slate-500/12 text-slate-700 dark:bg-slate-400/15 dark:text-slate-300',
  Bronze: 'bg-orange-600/12 text-orange-800 dark:bg-orange-400/15 dark:text-orange-300',
};

export function TierBadge({ tier }: { tier: string }) {
  return (
    <span
      className={`inline-block rounded px-1.5 text-xs leading-5 font-medium ${TIER_STYLE[tier] ?? 'bg-muted text-muted-foreground'}`}
    >
      {tier}
    </span>
  );
}

const STATUS_STYLE: Record<string, string> = {
  pending: 'text-muted-foreground',
  confirmed: 'text-delta',
  shipped: 'text-foreground',
  delivered: 'text-lakebase-ink',
  cancelled: 'text-live-ink',
};

export function OrderFeed({ result }: { result: TileResult | undefined }) {
  const rows = result?.rows ?? [];
  return (
    <Tile
      tile="feed"
      className="h-full"
      title="Newest orders, enriched as they land"
      sources={
        <>
          <Source kind="lakebase" label="orders · order_items" />
          <Source kind="delta" label="CRM" />
          <Source kind="delta" label="campaigns" />
        </>
      }
      result={result}
    >
      <table className="w-full table-fixed text-sm">
        <thead className="text-xs text-muted-foreground">
          <tr className="text-left">
            <th className="w-[72px] pb-1.5 font-normal 2xl:w-[100px]">Time</th>
            <th className="w-[84px] pb-1.5 font-normal 2xl:w-[132px]">Order</th>
            <th className="pb-1.5 font-normal">Customer</th>
            <th className="w-[24%] pb-1.5 font-normal">Campaign</th>
            <th className="w-[80px] pb-1.5 text-right font-normal">Total</th>
          </tr>
        </thead>
        <tbody>
          {rows.slice(0, 11).map((r) => (
            <tr key={num(r.id)} className="row-in border-t border-border/60">
              <td className="truncate py-1 font-mono text-xs text-muted-foreground">
                <span className="2xl:hidden">{clock(num(r.created_ms))}</span>
                <span className="hidden 2xl:inline">{clock(num(r.created_ms), true)}</span>
              </td>
              <td className="truncate tabular-nums">
                #{num(r.id)}{' '}
                <span className={`ml-1 hidden text-xs 2xl:inline ${STATUS_STYLE[str(r.status)] ?? ''}`}>
                  {str(r.status)}
                </span>
              </td>
              <td className="truncate pr-2">
                <TierBadge tier={str(r.tier)} /> {str(r.customer)}
              </td>
              <td className="truncate pr-2 text-muted-foreground">{str(r.campaign)}</td>
              <td className="text-right font-medium tabular-nums">{usdCents(num(r.total))}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </Tile>
  );
}
