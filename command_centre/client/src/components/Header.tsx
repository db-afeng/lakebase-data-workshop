import { Switch, TabsList, TabsTrigger } from '@databricks/appkit-ui/react';
import { Activity, ArrowUpRight, Gauge, LayoutDashboard, Store } from 'lucide-react';
import type { ReactNode } from 'react';
import type { LiveState } from '@/lib/live';
import { useNow } from '@/lib/live';
import { ago, count, queryTime } from '@/lib/format';
import { ThemeToggle } from './theme';
import { useSql } from './Tile';

function storefrontUrl(live: LiveState): string | null {
  const m = live.meta;
  if (!m?.appName || !m.storefrontApp) return null;
  const { origin } = window.location;
  if (!origin.includes(`//${m.appName}-`)) return null;
  return origin.replace(`//${m.appName}-`, `//${m.storefrontApp}-`);
}

/** The Databricks brick mark (official artwork), coloured by the live accent. */
function BrickMark({ className = '' }: { className?: string }) {
  return (
    <svg viewBox="0 0 300 331" className={className} role="img" aria-label="Databricks">
      <path
        fill="currentColor"
        d="M283.923 136.449L150.144 213.624L6.88995 131.168L0 134.982V194.844L150.144 281.115L283.923 204.234V235.926L150.144 313.1L6.88995 230.644L0 234.458V244.729L150.144 331L300 244.729V184.867L293.11 181.052L150.144 263.215L16.0766 186.334V154.643L150.144 231.524L300 145.253V86.2713L292.536 81.8697L150.144 163.739L22.9665 90.9663L150.144 17.8998L254.641 78.055L263.828 72.773V65.4371L150.144 0L0 86.2713V95.6613L150.144 181.933L283.923 104.758V136.449Z"
      />
    </svg>
  );
}

function Stat({ label, title, children }: { label: string; title: string; children: ReactNode }) {
  return (
    <div title={title} className="leading-tight">
      <div className="text-xs text-muted-foreground">{label}</div>
      <div className="mt-0.5 text-sm font-semibold tabular-nums">{children}</div>
    </div>
  );
}

/**
 * Freshness meter. "Data age" is how old the newest order on screen is, on the server's clock: it is the time
 * from the order's commit in Lakebase to now, so it includes the poll interval, the RT query and the push.
 */
function Freshness({ live }: { live: LiveState }) {
  const now = useNow(100);
  const f = live.freshness;
  const serverNow = now + live.skewMs;
  const age = f?.newestOrderMs ? serverNow - f.newestOrderMs : null;
  const lag = f?.snapshotMs && f.newestOrderMs ? f.snapshotMs - f.newestOrderMs : null;
  const tone =
    age === null
      ? 'text-muted-foreground'
      : age < 2500
        ? 'text-lakebase-ink'
        : age < 6000
          ? 'text-warn-ink'
          : 'text-live-ink';
  return (
    <div className="flex items-end gap-6">
      <div title="Newest order on screen: time since it was committed in Lakebase" className="leading-tight">
        <div className="text-xs text-muted-foreground">Data age</div>
        <div className={`mt-0.5 text-2xl font-semibold tabular-nums ${tone}`}>{age === null ? '–' : ago(age)}</div>
      </div>
      <Stat
        label="Snapshot lag"
        title="How much older than the query snapshot the newest order was. Near zero = every commit is visible."
      >
        {lag === null ? '–' : ago(Math.max(0, lag))}
      </Stat>
      <Stat
        label="Live query p50"
        title="Median Real-Time warehouse round trip of the live statement (KPIs, chart, feed, storefront orders)"
      >
        {f?.pulseP50Ms ? queryTime(f.pulseP50Ms) : '–'}
      </Stat>
      <Stat
        label="Statements / min"
        title="Analytical statements per minute against live Lakebase tables, shared by every viewer"
      >
        {f ? count(f.queriesPerMin) : '–'}
      </Stat>
      <Stat label="Viewers" title="People watching this dashboard (they share one poller)">
        {live.viewers}
      </Stat>
    </div>
  );
}

export type TabName = 'live-ops' | 'ltap-latency';

const TAB_TRIGGER =
  'h-auto flex-none gap-1.5 rounded-none border-x-0 border-t-0 border-b-2 border-transparent px-3 pt-1 pb-2 text-muted-foreground shadow-none data-[state=active]:border-live data-[state=active]:bg-transparent data-[state=active]:text-foreground data-[state=active]:shadow-none dark:text-muted-foreground dark:data-[state=active]:border-live dark:data-[state=active]:bg-transparent';

export function Header({ live, tab }: { live: LiveState; tab: TabName }) {
  const { showSql, setShowSql } = useSql();
  const store = storefrontUrl(live);
  const isLive = live.connected && live.status === 'live';
  const state = isLive ? 'Live' : live.status === 'error' ? 'Error' : 'Connecting';
  return (
    <header className="sticky top-0 z-20 border-b bg-background">
      <div className="mx-auto flex max-w-[1800px] flex-wrap items-end gap-x-10 gap-y-3 px-6 pt-4 pb-3">
        <div className="flex items-center gap-3 self-center">
          <BrickMark className="h-6 w-6 shrink-0 text-live-ink" />
          <div>
            <div className="flex items-center gap-3">
              <h1 className="text-lg leading-tight font-semibold">DataCart Command Centre</h1>
              <span
                className={`inline-flex items-center gap-1.5 text-xs font-medium ${isLive ? 'text-foreground' : 'text-muted-foreground'}`}
              >
                <span className={`h-2 w-2 rounded-full ${isLive ? 'bg-live' : 'bg-muted-foreground'}`} />
                {state}
              </span>
            </div>
            <p className="text-sm text-muted-foreground">
              Live storefront tables in Lakebase, queried by Lakehouse//RT
            </p>
          </div>
        </div>
        <Freshness live={live} />
        <div className="ml-auto flex items-center gap-4 self-center text-sm">
          {tab === 'live-ops' && (
            <label className="flex cursor-pointer items-center gap-2">
              <Switch checked={showSql} onCheckedChange={setShowSql} /> Show SQL
            </label>
          )}
          {store && (
            <a
              href={store}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1.5 font-medium hover:bg-muted"
            >
              <Store className="h-4 w-4" /> Open storefront
              <ArrowUpRight className="h-3.5 w-3.5 text-muted-foreground" />
            </a>
          )}
          <ThemeToggle />
        </div>
      </div>
      <div className="mx-auto max-w-[1800px] px-6">
        {/* Inside the <Tabs> root in App.tsx, so these triggers drive its content panels. */}
        <TabsList className="h-auto gap-2 rounded-none bg-transparent p-0">
          <TabsTrigger value="live-ops" className={TAB_TRIGGER}>
            <LayoutDashboard className="h-4 w-4" /> Command Centre
          </TabsTrigger>
          <TabsTrigger value="ltap-latency" className={TAB_TRIGGER}>
            <Gauge className="h-4 w-4" /> LTAP Latency Explanation
          </TabsTrigger>
        </TabsList>
      </div>
      {live.status !== 'live' && (
        <div className="border-t bg-muted/60 px-6 py-2 text-sm text-muted-foreground">
          <Activity className="mr-1.5 inline h-4 w-4" />
          {live.message ?? 'Waiting for the Real-Time warehouse…'}
          {live.warehouseState &&
            live.warehouseState !== 'RUNNING' &&
            ` (warehouse ${live.warehouseState.toLowerCase()})`}
        </div>
      )}
    </header>
  );
}
