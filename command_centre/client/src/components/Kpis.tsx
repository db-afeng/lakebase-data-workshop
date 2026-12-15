import { Card } from '@databricks/appkit-ui/react';
import { ArrowDownRight, ArrowUpRight } from 'lucide-react';
import type { ReactNode } from 'react';
import type { Row, TileResult } from '../../../shared/frame';
import { count, first, growth, num, pct, signedPct, usd, usdCents, usdCompact } from '@/lib/format';
import { useTween } from '@/lib/useTween';

function Delta({ value, label }: { value: number | null; label: string }) {
  if (value === null) return <span className="text-muted-foreground">{label}</span>;
  const up = value >= 0;
  return (
    <span
      className={`inline-flex flex-wrap items-center gap-x-1 font-medium ${up ? 'text-lakebase-ink' : 'text-live-ink'}`}
    >
      <span className="inline-flex items-center">
        {up ? <ArrowUpRight className="h-4 w-4" /> : <ArrowDownRight className="h-4 w-4" />}
        {signedPct(value)}
      </span>
      <span className="font-normal text-muted-foreground">{label}</span>
    </span>
  );
}

function Kpi({
  label,
  value,
  sub,
  lead = false,
  extra,
}: {
  label: string;
  value: string;
  sub: ReactNode;
  lead?: boolean;
  extra?: ReactNode;
}) {
  return (
    <div className="min-w-0 py-4 xl:border-l xl:px-5 xl:first:border-l-0 xl:first:pl-0">
      <div className="text-sm text-muted-foreground">{label}</div>
      <div className="mt-1 flex items-end gap-3">
        <span className={`leading-none font-semibold tabular-nums ${lead ? 'text-[32px]' : 'text-2xl'}`}>{value}</span>
        {extra}
      </div>
      <div className="mt-2 text-sm">{sub}</div>
    </div>
  );
}

function Sparkline({ values, color }: { values: number[]; color: string }) {
  if (values.length < 2) return null;
  const w = 72;
  const h = 22;
  const max = Math.max(...values, 1);
  const min = Math.min(...values);
  const pts = values.map((v, i) => {
    const x = (i / (values.length - 1)) * w;
    const y = h - ((v - min) / (max - min || 1)) * (h - 2) - 1;
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  });
  return (
    <svg width={w} height={h} className="overflow-visible">
      <polyline points={pts.join(' ')} fill="none" stroke={color} strokeWidth="1.8" strokeLinejoin="round" />
    </svg>
  );
}

export function Kpis({
  pulse,
  categories,
  perMinute,
}: {
  pulse: TileResult | undefined;
  categories: TileResult | undefined;
  perMinute: number[];
}) {
  const p: Row = first(pulse?.rows);
  const revenueToday = useTween(num(p.revenue_today));
  const revenueHour = useTween(num(p.revenue_last_hour));
  const ordersMin = useTween(num(p.orders_last_min), 600);
  const aov = useTween(num(p.aov_15m));
  const carts = useTween(num(p.open_carts));
  const cartValue = useTween(num(p.open_cart_value));
  const cats = categories?.rows ?? [];
  const rev = cats.reduce((s, r) => s + num(r.revenue), 0);
  const cost = cats.reduce((s, r) => s + num(r.cost), 0);
  const margin = useTween(rev ? (rev - cost) / rev : 0);
  const loading = !pulse;
  return (
    <Card className="gap-0 rounded-lg px-6 py-2 shadow-none">
      <div className="grid grid-cols-2 gap-x-6 md:grid-cols-3 xl:grid-cols-[1.3fr_repeat(5,minmax(0,1fr))] xl:gap-x-0">
        <Kpi
          lead
          label="Revenue today"
          value={loading ? '…' : usd(revenueToday)}
          sub={<Delta value={growth(num(p.revenue_today), num(p.ly_revenue_today))} label="vs same time last year" />}
        />
        <Kpi
          label="Revenue, last 60 min"
          value={loading ? '…' : usdCompact(revenueHour)}
          sub={<Delta value={growth(num(p.revenue_last_hour), num(p.ly_revenue_last_hour))} label="vs last year" />}
        />
        <Kpi
          label="Orders per minute"
          value={loading ? '…' : count(ordersMin)}
          sub={<span className="text-muted-foreground">{(num(p.orders_last_min) / 60).toFixed(1)} per second</span>}
          extra={<Sparkline values={perMinute} color="var(--live)" />}
        />
        <Kpi
          label="Avg order value"
          value={loading ? '…' : usdCents(aov)}
          sub={<span className="text-muted-foreground">Last 15 min</span>}
        />
        <Kpi
          label="Open carts"
          value={loading ? '…' : count(carts)}
          sub={<span className="text-muted-foreground">{usdCompact(cartValue)} in carts</span>}
        />
        <Kpi
          label="Gross margin"
          value={categories ? pct(margin) : '…'}
          sub={<span className="text-muted-foreground">Last 60 min, at ERP cost</span>}
        />
      </div>
    </Card>
  );
}
