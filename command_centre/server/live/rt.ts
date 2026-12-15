/**
 * Statement Execution API against the Real-Time (Lakehouse//RT) warehouse. RT only accepts this API (no Thrift).
 * INLINE + JSON_ARRAY, a short server-side wait, then fast polling, the same call shape as the benchmark suite.
 */
import type { WorkspaceClient } from '@databricks/appkit';
import type { Cell, Row } from '../../shared/frame';

const NUMERIC = new Set(['INT', 'LONG', 'SHORT', 'BYTE', 'DECIMAL', 'DOUBLE', 'FLOAT']);

export interface RtResult {
  rows: Row[];
  ms: number;
  error: string | null;
}

function convert(value: string | null, type: string | undefined): Cell {
  if (value === null || value === undefined) return null;
  if (type && NUMERIC.has(type)) return Number(value);
  if (type === 'BOOLEAN') return value === 'true';
  return value;
}

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

export async function runStatement(
  wc: WorkspaceClient,
  warehouseId: string,
  statement: string,
  timeoutMs = 60_000
): Promise<RtResult> {
  const t0 = performance.now();
  try {
    let resp = await wc.statementExecution.executeStatement({
      statement,
      warehouse_id: warehouseId,
      wait_timeout: '10s',
      on_wait_timeout: 'CONTINUE',
      disposition: 'INLINE',
      format: 'JSON_ARRAY',
    });
    const id = resp.statement_id;
    let wait = 20;
    while (resp.status?.state === 'PENDING' || resp.status?.state === 'RUNNING') {
      if (performance.now() - t0 > timeoutMs) {
        if (id) await wc.statementExecution.cancelExecution({ statement_id: id }).catch(() => undefined);
        return { rows: [], ms: performance.now() - t0, error: `timed out after ${timeoutMs / 1000}s` };
      }
      await sleep(wait);
      wait = Math.min(100, wait * 1.5);
      resp = await wc.statementExecution.getStatement({ statement_id: id! });
    }
    const ms = performance.now() - t0;
    if (resp.status?.state !== 'SUCCEEDED') {
      return { rows: [], ms, error: resp.status?.error?.message ?? `statement ${resp.status?.state}` };
    }
    const cols = resp.manifest?.schema?.columns ?? [];
    const data = resp.result?.data_array ?? [];
    const rows = data.map((r) => {
      const o: Row = {};
      cols.forEach((c, i) => {
        o[c.name ?? `col_${i}`] = convert(r[i] ?? null, c.type_name);
      });
      return o;
    });
    return { rows, ms, error: null };
  } catch (e) {
    return { rows: [], ms: performance.now() - t0, error: (e as Error).message };
  }
}
