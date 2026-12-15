import { Truck } from 'lucide-react';
import type { Row, TileResult } from '../../../shared/frame';
import { count, num, str } from '@/lib/format';
import { useNow } from '@/lib/live';
import { Source, Tile } from './Tile';

type Risk = { level: 0 | 1 | 2 | 3; label: string; cls: string };

// Only the alarm states get a filled badge; the rest read as plain text so the column doesn't shout.
function assess(r: Row, now: number): Risk & { runout: number | null; eta: number | null } {
  const stock = num(r.stock);
  const runout = r.minutes_to_stockout == null ? null : num(r.minutes_to_stockout);
  const lead = num(r.lead_time_minutes);
  const eta = r.po_eta_ms == null ? null : (num(r.po_eta_ms) - now) / 60_000;
  if (stock <= 0)
    return {
      level: 3,
      label: 'Out of stock',
      cls: 'rounded px-1.5 bg-live-ink text-white dark:text-navy',
      runout,
      eta,
    };
  if (runout !== null && runout < lead && (eta === null || eta > runout))
    return { level: 2, label: 'Runs out before restock', cls: 'rounded px-1.5 bg-live/15 text-live-ink', runout, eta };
  if (eta !== null) return { level: 1, label: 'Restock', cls: 'text-delta', runout, eta };
  if (runout !== null && runout < lead * 2) return { level: 1, label: 'Watch', cls: 'text-warn-ink', runout, eta };
  return { level: 0, label: 'Healthy', cls: 'text-muted-foreground', runout, eta };
}

const mins = (m: number | null) => (m === null ? '–' : m < 1 ? `${Math.round(m * 60)} s` : `${m.toFixed(1)} min`);

/** Live stock and sales velocity (Lakebase) against supplier lead time (ERP); open purchase orders from Lakebase. */
export function Stockout({ result }: { result: TileResult | undefined }) {
  const now = useNow(1000);
  const rows = (result?.rows ?? [])
    .map((r) => ({ r, a: assess(r, now) }))
    .sort((x, y) => y.a.level - x.a.level || (x.a.runout ?? 1e9) - (y.a.runout ?? 1e9))
    .slice(0, 7);
  const atRisk = (result?.rows ?? []).filter((r) => assess(r, now).level >= 2).length;
  return (
    <Tile
      tile="stockout"
      className="h-full"
      title={`Stockout risk${atRisk ? `: ${atRisk} product${atRisk > 1 ? 's need' : ' needs'} attention` : ''}`}
      sources={
        <>
          <Source kind="lakebase" label="inventory · order_items · purchase_orders" />
          <Source kind="delta" label="ERP lead times" />
        </>
      }
      result={result}
    >
      <table className="w-full text-sm">
        <thead className="text-xs text-muted-foreground">
          <tr className="text-left">
            <th className="pb-1.5 font-normal">Product</th>
            <th className="pb-1.5 text-right font-normal">Stock</th>
            <th className="pb-1.5 text-right font-normal">Selling</th>
            <th className="pb-1.5 text-right font-normal">Runs out in</th>
            <th className="pb-1.5 text-right font-normal">Lead time</th>
            <th className="pb-1.5 pl-4 font-normal">Status</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(({ r, a }) => (
            <tr key={num(r.id)} className="border-t border-border/60">
              <td className="max-w-[220px] truncate py-1.5">
                {str(r.name)} <span className="ml-1 font-mono text-xs text-muted-foreground">{str(r.sku)}</span>
              </td>
              <td className="text-right tabular-nums">{count(num(r.stock))}</td>
              <td className="text-right tabular-nums text-muted-foreground">{count(num(r.units_per_min))}/min</td>
              <td className={`text-right font-medium tabular-nums ${a.level >= 2 ? 'text-live-ink' : ''}`}>
                {mins(a.runout)}
              </td>
              <td className="text-right tabular-nums text-muted-foreground">{num(r.lead_time_minutes)} min</td>
              <td className="pl-4">
                <span className={`inline-flex items-center gap-1.5 text-sm leading-6 font-medium ${a.cls}`}>
                  {a.eta !== null && <Truck className="h-3.5 w-3.5" />}
                  {a.label}
                  {a.eta !== null && (
                    <span className="font-normal text-muted-foreground">
                      {a.level === 1 ? 'arrives in' : '· ETA'} {mins(Math.max(0, a.eta))}
                    </span>
                  )}
                </span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </Tile>
  );
}
