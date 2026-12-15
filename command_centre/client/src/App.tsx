import { Tabs, TabsContent } from '@databricks/appkit-ui/react';
import { useEffect, useMemo, useState } from 'react';
import { Toaster } from 'sonner';
import { Campaigns, Categories, Segments } from '@/components/Breakdowns';
import { Header, type TabName } from '@/components/Header';
import { Kpis } from '@/components/Kpis';
import { LiveChart, Trend } from '@/components/LiveChart';
import { OrderFeed, Pipeline, StorefrontOrders } from '@/components/Orders';
import { Stockout } from '@/components/Stockout';
import { Source, SqlProvider } from '@/components/Tile';
import { ThemeProvider } from '@/components/theme';
import { Explainer } from '@/explain/Explainer';
import { num, str } from '@/lib/format';
import { useLive, useMe } from '@/lib/live';

/** The open tab lives in the URL hash, so `#ltap-latency` deep-links to the explainer and Back works. */
const tabFromHash = (): TabName => (window.location.hash === '#ltap-latency' ? 'ltap-latency' : 'live-ops');

function useTab(): [TabName, (t: TabName) => void] {
  const [tab, setTab] = useState<TabName>(tabFromHash);
  useEffect(() => {
    const onHash = () => setTab(tabFromHash());
    window.addEventListener('hashchange', onHash);
    return () => window.removeEventListener('hashchange', onHash);
  }, []);
  const select = (t: TabName) => {
    setTab(t);
    window.location.hash = t === 'live-ops' ? '' : t;
  };
  return [tab, select];
}

function Dashboard() {
  const [tab, setTab] = useTab();
  const live = useLive();
  const me = useMe();
  const t = live.tiles;
  const snapshotMs = live.freshness?.snapshotMs ?? null;

  // orders per minute over the last 15 minutes, for the KPI sparkline (complete minutes only)
  const perMinute = useMemo(() => {
    const rows = (t.live_series?.rows ?? []).filter((r) => str(r.series) === 'live');
    const end = snapshotMs ?? 0; // no snapshot yet means no rows either
    const byMin = new Map<number, number>();
    for (const r of rows) {
      const m = Math.floor(num(r.bucket_ms) / 60_000);
      if ((m + 1) * 60_000 <= end) byMin.set(m, (byMin.get(m) ?? 0) + num(r.orders));
    }
    return [...byMin.entries()].sort((a, b) => a[0] - b[0]).map(([, v]) => v);
  }, [t.live_series, snapshotMs]);

  return (
    <Tabs
      value={tab}
      onValueChange={(v) => setTab(v as TabName)}
      className="min-h-screen gap-0 bg-background text-foreground"
    >
      <Header live={live} tab={tab} />
      <TabsContent value="ltap-latency" className="px-6 pt-8">
        <Explainer live={live} />
      </TabsContent>
      <TabsContent value="live-ops" className="mx-auto w-full max-w-[1800px] px-6 pt-5 pb-8">
        <Kpis pulse={t.pulse} categories={t.categories} perMinute={perMinute} />
        <div className="mt-6 grid grid-cols-1 gap-4 xl:grid-cols-12">
          <div className="xl:col-span-6">
            <LiveChart result={t.live_series} snapshotMs={snapshotMs} />
          </div>
          <div className="xl:col-span-3">
            <Trend result={t.trend} />
          </div>
          <div className="flex flex-col gap-4 xl:col-span-3">
            <Pipeline pulse={t.pulse} />
            <StorefrontOrders result={t.storefront_orders} me={me} />
          </div>
        </div>
        <div className="mt-4 grid grid-cols-1 gap-4 xl:grid-cols-12">
          <div className="xl:col-span-5">
            <OrderFeed result={t.feed} />
          </div>
          <div className="xl:col-span-3">
            <Categories result={t.categories} />
          </div>
          <div className="xl:col-span-4">
            <Campaigns result={t.campaigns} />
          </div>
        </div>
        <div className="mt-4 grid grid-cols-1 gap-4 xl:grid-cols-12">
          <div className="xl:col-span-7">
            <Stockout result={t.stockout} />
          </div>
          <div className="xl:col-span-5">
            <Segments result={t.segments} />
          </div>
        </div>
        {live.meta && (
          <footer className="mt-6 flex flex-wrap items-baseline justify-between gap-x-6 gap-y-2 border-t pt-4 text-xs text-muted-foreground">
            <span className="flex flex-wrap items-center gap-x-4 gap-y-1">
              <Source kind="lakebase" label={`Lakebase Postgres, live: ${live.meta.liveSchema}`} />
              <Source kind="delta" label={`Delta lakehouse: ${live.meta.lakehouseSchema}`} />
              <span>
                Real-Time warehouse {live.meta.warehouseName ?? live.meta.warehouseId} · business day in{' '}
                {live.meta.timezone}
              </span>
            </span>
            <span>Every number is a SQL query on the live tables. No CDC, sync job or pipeline in between.</span>
          </footer>
        )}
      </TabsContent>
    </Tabs>
  );
}

export default function App() {
  return (
    <ThemeProvider>
      <SqlProvider>
        <Dashboard />
        <Toaster position="bottom-right" />
      </SqlProvider>
    </ThemeProvider>
  );
}
