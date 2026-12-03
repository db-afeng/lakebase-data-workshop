import {
  BarChart,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Empty,
  EmptyDescription,
  EmptyHeader,
  EmptyTitle,
  Skeleton,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@databricks/appkit-ui/react';
import { Database } from 'lucide-react';
import { Link } from 'react-router';
import { StockBadge } from '@/components/product';
import { money, type ProductInsight } from '@/lib/api';
import { useApp } from '@/lib/store';
import { useFetch } from '@/lib/useFetch';

/**
 * Store insights, read straight from the Lakebase synced table <ANALYTICS_SCHEMA>.product_insights_synced.
 * The app does no aggregation: the SDP pipeline in the lakehouse computed every number on this page.
 */
export function InsightsPage() {
  const { runtime } = useApp();
  const { data, error, loading } = useFetch<{ available: boolean; products: ProductInsight[] }>('/api/insights');

  if (error) return <p className="text-destructive">Could not load insights: {error}</p>;
  if (loading && !data) {
    return (
      <div className="space-y-6">
        <div className="grid gap-4 grid-cols-2 lg:grid-cols-4">
          {[0, 1, 2, 3].map((i) => (
            <Skeleton key={i} className="h-28" />
          ))}
        </div>
        <Skeleton className="h-80" />
      </div>
    );
  }
  if (!data?.available || data.products.length === 0) {
    return (
      <Empty>
        <EmptyHeader>
          <EmptyTitle>Insights are not synced yet</EmptyTitle>
          <EmptyDescription>
            Run notebook 04 to build the pipeline and sync <code>product_insights</code> back to Lakebase.
          </EmptyDescription>
        </EmptyHeader>
      </Empty>
    );
  }

  const rows = data.products;
  const revenue30 = rows.reduce((s, r) => s + r.revenue_30d, 0);
  const units30 = rows.reduce((s, r) => s + r.units_sold_30d, 0);
  const restock = rows.filter((r) => r.stock_status !== 'in_stock');
  const reviewed = rows.filter((r) => r.review_count > 0);
  const avgRating =
    reviewed.reduce((s, r) => s + r.avg_rating * r.review_count, 0) /
    Math.max(
      1,
      reviewed.reduce((s, r) => s + r.review_count, 0)
    );
  const refreshed = new Date(rows[0].refreshed_at);
  const top = [...rows].sort((a, b) => b.revenue_30d - a.revenue_30d).slice(0, 10);
  const source = `${runtime?.analytics_schema ?? '<schema>'}.product_insights_synced`;

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-2xl font-bold">Store insights</h2>
        <p className="flex items-center gap-1 text-sm text-muted-foreground">
          <Database className="h-4 w-4" /> Computed by the lakehouse pipeline, synced to Lakebase ({source}). Refreshed{' '}
          {refreshed.toLocaleString()}.
        </p>
      </div>

      <div className="grid gap-4 grid-cols-2 lg:grid-cols-4">
        <Kpi label="Revenue" period="last 30 days" value={money(revenue30)} />
        <Kpi label="Units sold" period="last 30 days" value={units30.toLocaleString()} />
        <Kpi
          label="Products to restock"
          period="at or below reorder level"
          value={`${restock.length} of ${rows.length}`}
          tone={restock.length > 0 ? 'warning' : undefined}
        />
        <Kpi label="Average rating" period="all reviews" value={`${avgRating.toFixed(2)} / 5`} />
      </div>

      <Card>
        <CardHeader>
          <CardTitle>{top[0]?.name} leads revenue over the last 30 days</CardTitle>
          <CardDescription>Top 10 products by revenue, last 30 days (USD)</CardDescription>
        </CardHeader>
        <CardContent>
          <BarChart
            // Horizontal bars draw the first category at the bottom, so reverse to put the leader on top.
            data={[...top].reverse().map((r) => ({ product: r.name, revenue: Math.round(r.revenue_30d) }))}
            xKey="product"
            yKey="revenue"
            orientation="horizontal"
            height={360}
            valueFormatter={(v) => money(Number(v))}
            ariaLabel="Revenue by product, last 30 days"
          />
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>
            {restock.length > 0 ? `${restock.length} products need restocking` : 'Stock levels are healthy'}
          </CardTitle>
          <CardDescription>Ranked by all-time units sold. Stock as of the last pipeline run.</CardDescription>
        </CardHeader>
        <CardContent>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead className="w-12">Rank</TableHead>
                <TableHead>Product</TableHead>
                <TableHead className="text-right">Units (30d)</TableHead>
                <TableHead className="text-right">Units (all)</TableHead>
                <TableHead className="text-right">Revenue (all)</TableHead>
                <TableHead className="text-right">On hand</TableHead>
                <TableHead>Stock</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {rows.map((r) => (
                <TableRow key={r.product_id}>
                  <TableCell>{r.sales_rank}</TableCell>
                  <TableCell>
                    <Link to={`/product/${r.product_id}`} className="hover:text-primary">
                      {r.name}
                    </Link>
                    <div className="text-xs text-muted-foreground">{r.category}</div>
                  </TableCell>
                  <TableCell className="text-right tabular-nums">{r.units_sold_30d}</TableCell>
                  <TableCell className="text-right tabular-nums">{r.units_sold}</TableCell>
                  <TableCell className="text-right tabular-nums">{money(r.revenue)}</TableCell>
                  <TableCell className="text-right tabular-nums">{r.stock_on_hand}</TableCell>
                  <TableCell>
                    <StockBadge stock={r.stock_on_hand} reorderLevel={r.reorder_level} />
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </CardContent>
      </Card>
    </div>
  );
}

function Kpi({ label, period, value, tone }: { label: string; period: string; value: string; tone?: 'warning' }) {
  return (
    <Card className="py-4 gap-1">
      <CardContent className="px-4">
        <div className="text-sm text-muted-foreground">{label}</div>
        <div className={`text-2xl font-bold tabular-nums ${tone === 'warning' ? 'text-warning' : ''}`}>{value}</div>
        <div className="text-xs text-muted-foreground">{period}</div>
      </CardContent>
    </Card>
  );
}
