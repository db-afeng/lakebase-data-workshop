import type { Cell, Row } from '../../../shared/frame';

export const num = (v: Cell | undefined): number => (typeof v === 'number' ? v : v == null ? 0 : Number(v) || 0);
export const str = (v: Cell | undefined): string => (v == null ? '' : String(v));

const compactUsd = new Intl.NumberFormat('en-US', {
  style: 'currency',
  currency: 'USD',
  notation: 'compact',
  maximumFractionDigits: 1,
});
const wholeUsd = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 0 });
const centsUsd = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', minimumFractionDigits: 2 });
const int = new Intl.NumberFormat('en-US', { maximumFractionDigits: 0 });

export const usdCompact = (n: number) => compactUsd.format(n);
export const usd = (n: number) => wholeUsd.format(n);
export const usdCents = (n: number) => centsUsd.format(n);
export const count = (n: number) => int.format(n);
export const pct = (n: number, digits = 1) => `${(n * 100).toFixed(digits)}%`;
export const signedPct = (n: number) => `${n >= 0 ? '+' : '−'}${Math.abs(n * 100).toFixed(1)}%`;

export function growth(now: number, before: number): number | null {
  if (!before) return null;
  return now / before - 1;
}

export function ago(ms: number): string {
  if (ms < 1000) return `${Math.max(0, Math.round(ms))} ms`;
  if (ms < 60_000) return `${(ms / 1000).toFixed(1)} s`;
  return `${Math.floor(ms / 60_000)}m ${Math.round((ms % 60_000) / 1000)}s`;
}

/** Round trip of a statement: milliseconds under a second, seconds above. */
export const queryTime = (ms: number) => (ms < 1000 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(1)} s`);

export function clock(ms: number, withMs = false): string {
  const d = new Date(ms);
  const base = d.toLocaleTimeString('en-GB', { hour12: false });
  return withMs ? `${base}.${String(d.getMilliseconds()).padStart(3, '0')}` : base;
}

export const first = (rows: Row[] | undefined): Row => rows?.[0] ?? {};
