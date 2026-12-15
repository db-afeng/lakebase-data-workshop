import { Card, Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@databricks/appkit-ui/react';
import { AlertTriangle, Code2 } from 'lucide-react';
import { createContext, useContext, useState, type ReactNode } from 'react';
import type { TileName, TileResult } from '../../../shared/frame';
import { ago, queryTime } from '@/lib/format';
import { useNow } from '@/lib/live';

// ---- "Show SQL": a header switch reveals a code button on every tile; the dialog shows the exact statement. ----
interface SqlState {
  showSql: boolean;
  setShowSql: (v: boolean) => void;
  open: (tile: TileName, title: string) => void;
}
const SqlContext = createContext<SqlState>({ showSql: false, setShowSql: () => undefined, open: () => undefined });
export const useSql = () => useContext(SqlContext);

export function SqlProvider({ children }: { children: ReactNode }) {
  const [showSql, setShowSql] = useState(false);
  const [current, setCurrent] = useState<{ tile: TileName; title: string } | null>(null);
  const [sql, setSql] = useState<Record<string, string>>({});
  const open = (tile: TileName, title: string) => {
    setCurrent({ tile, title });
    fetch('/api/live/queries')
      .then((r) => r.json() as Promise<Record<string, string>>)
      .then(setSql, () => undefined);
  };
  return (
    <SqlContext.Provider value={{ showSql, setShowSql, open }}>
      {children}
      <Dialog open={current !== null} onOpenChange={(o) => !o && setCurrent(null)}>
        <DialogContent className="sm:max-w-4xl">
          <DialogHeader>
            <DialogTitle>{current?.title}</DialogTitle>
            <DialogDescription>
              Plain Databricks SQL on the Real-Time warehouse. Tables under the Lakebase catalog are the live Postgres
              tables the storefront writes; the rest are Delta tables in the lakehouse. One statement, one snapshot.
            </DialogDescription>
          </DialogHeader>
          <pre className="max-h-[60vh] overflow-auto rounded-lg bg-muted p-4 font-mono text-xs leading-relaxed">
            <code>{current ? (sql[current.tile] ?? 'Loading…') : ''}</code>
          </pre>
        </DialogContent>
      </Dialog>
    </SqlContext.Provider>
  );
}

// ---- Data sources: the Lakebase mark (live Postgres table) or the Delta Lake mark (Delta table in the lakehouse). ----
/** The Lakebase mark, in its own colours. */
function LakebaseIcon({ className = '' }: { className?: string }) {
  return <img src="/lakebase.png" alt="" aria-hidden className={className} />;
}

/** The Delta Lake mark, in its own colour. */
function DeltaIcon({ className = '' }: { className?: string }) {
  return <img src="/delta-lake.png" alt="" aria-hidden className={className} />;
}

export function Source({ kind, label }: { kind: 'lakebase' | 'delta'; label: string }) {
  const lakebase = kind === 'lakebase';
  return (
    <span
      className="inline-flex items-center gap-1.5 text-xs text-muted-foreground"
      title={lakebase ? 'Live Lakebase Postgres table, read by Lakehouse//RT' : 'Delta table in the lakehouse'}
    >
      {lakebase ? <LakebaseIcon className="h-3.5 w-3.5 shrink-0" /> : <DeltaIcon className="h-3.5 w-3.5 shrink-0" />}
      {label}
    </span>
  );
}

export function Tile({
  tile,
  title,
  sources,
  result,
  className = '',
  children,
}: {
  tile: TileName;
  title: string;
  sources: ReactNode;
  result: TileResult | undefined;
  className?: string;
  children: ReactNode;
}) {
  const { showSql, open } = useSql();
  const now = useNow(500);
  const age = result ? now - result.at : null;
  return (
    <Card className={`flex flex-col gap-0 overflow-hidden rounded-lg py-0 shadow-none ${className}`}>
      <div className="px-5 pt-4 pb-3">
        <div className="flex items-start justify-between gap-3">
          <h3 className="min-w-0 text-base leading-snug font-semibold text-balance">{title}</h3>
          {showSql && (
            <button
              type="button"
              onClick={() => open(tile, title)}
              className="inline-flex shrink-0 items-center gap-1 rounded-md border px-2 py-0.5 text-xs font-medium hover:bg-muted"
            >
              <Code2 className="h-3.5 w-3.5" /> SQL
            </button>
          )}
        </div>
        <div className="mt-1.5 flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
          <div className="flex flex-wrap gap-x-3 gap-y-1">{sources}</div>
          <div className="flex items-center gap-2 text-xs text-muted-foreground tabular-nums">
            {result?.error && (
              <span className="inline-flex items-center gap-1 text-warn-ink" title={result.error}>
                <AlertTriangle className="h-3.5 w-3.5" /> Stale
              </span>
            )}
            {result && (
              <span title="Real-Time warehouse round trip for this statement · time since this tile refreshed">
                {queryTime(result.ms)} query · {age !== null && age >= 1000 ? `${ago(age)} ago` : 'just now'}
              </span>
            )}
          </div>
        </div>
      </div>
      <div className="flex-1 px-5 pb-4">{children}</div>
    </Card>
  );
}
