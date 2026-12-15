import { useMemo } from 'react';
import type { TileResult } from '../../../shared/frame';
import { clock, num, str, usdCompact } from '@/lib/format';
import { Chart, usePalette } from './Chart';
import { Source, Tile } from './Tile';

const WINDOW_MS = 15 * 60_000;

/** Revenue every 10 seconds for the last 15 minutes, against the same minutes last year. */
export function LiveChart({ result, snapshotMs }: { result: TileResult | undefined; snapshotMs: number | null }) {
  const pal = usePalette();
  const option = useMemo(() => {
    const rows = result?.rows ?? [];
    const end = snapshotMs ?? 0; // no snapshot yet means no rows either
    // drop the bucket still filling up, so the line doesn't dip at the right edge
    const complete = end - 10_000;
    const live = rows
      .filter((r) => str(r.series) === 'live' && num(r.bucket_ms) <= complete)
      .map((r) => [num(r.bucket_ms), Math.round(num(r.revenue))])
      .sort((a, b) => a[0] - b[0]);
    const ly = rows
      .filter((r) => str(r.series) === 'last_year')
      .flatMap((r) => {
        const t = num(r.bucket_ms);
        const v = Math.round(num(r.revenue));
        return [0, 10_000, 20_000, 30_000, 40_000, 50_000].map((d) => [t + d, v]);
      })
      .filter(([t]) => t >= end - WINDOW_MS && t <= complete)
      .sort((a, b) => a[0] - b[0]);
    return {
      animationDurationUpdate: 900,
      animationEasingUpdate: 'linear' as const,
      grid: { left: 56, right: 12, top: 32, bottom: 28 },
      legend: {
        top: 0,
        right: 8,
        textStyle: { color: pal.muted, fontSize: 12 },
        itemWidth: 16,
        itemHeight: 2,
        icon: 'rect',
        data: ['Live (Lakebase)', 'Same minutes last year (Delta)'],
      },
      tooltip: {
        trigger: 'axis',
        valueFormatter: (v: number) => usdCompact(v),
        axisPointer: { type: 'line' },
      },
      xAxis: {
        type: 'time',
        min: end - WINDOW_MS,
        max: end,
        axisLabel: { color: pal.muted, fontSize: 12, formatter: (v: number) => clock(v).slice(0, 5) },
        axisLine: { lineStyle: { color: pal.grid } },
        splitLine: { show: false },
      },
      yAxis: {
        type: 'value',
        axisLabel: { color: pal.muted, fontSize: 12, formatter: (v: number) => usdCompact(v) },
        splitLine: { lineStyle: { color: pal.grid } },
      },
      series: [
        {
          name: 'Same minutes last year (Delta)',
          type: 'line',
          data: ly,
          showSymbol: false,
          step: 'end',
          lineStyle: { color: pal.ly, width: 1.5, type: 'dashed' },
          itemStyle: { color: pal.ly },
          z: 1,
        },
        {
          name: 'Live (Lakebase)',
          type: 'line',
          data: live,
          showSymbol: false,
          smooth: 0.35,
          lineStyle: { color: pal.live, width: 2.2 },
          itemStyle: { color: pal.live },
          z: 2,
        },
      ],
    };
  }, [result, snapshotMs, pal]);
  return (
    <Tile
      tile="live_series"
      title="Revenue every 10 seconds vs same minutes last year"
      sources={
        <>
          <Source kind="lakebase" label="orders" />
          <Source kind="delta" label="sales history by minute" />
        </>
      }
      result={result}
      className="h-full"
    >
      <Chart option={option} height={300} />
    </Tile>
  );
}

/** 29 archived days from the lakehouse + today live from Lakebase, in one UNION ALL query. */
export function Trend({ result }: { result: TileResult | undefined }) {
  const pal = usePalette();
  const option = useMemo(() => {
    const rows = result?.rows ?? [];
    const hist = rows.filter((r) => str(r.series) === 'history').sort((a, b) => str(a.day).localeCompare(str(b.day)));
    const today = rows.filter((r) => str(r.series) === 'today');
    const ly = new Map(rows.filter((r) => str(r.series) === 'last_year').map((r) => [str(r.day), num(r.revenue)]));
    const days = [...hist, ...today].map((r) => str(r.day));
    const label = (d: string) => (today.some((t) => str(t.day) === d) ? 'Today' : d.slice(5));
    return {
      animationDurationUpdate: 700,
      grid: { left: 52, right: 8, top: 32, bottom: 28 },
      legend: {
        top: 0,
        right: 4,
        textStyle: { color: pal.muted, fontSize: 12 },
        itemWidth: 10,
        itemHeight: 10,
        icon: 'rect',
        data: ['History', 'Today', 'Last year'],
      },
      tooltip: { trigger: 'axis', valueFormatter: (v: number) => usdCompact(v) },
      xAxis: {
        type: 'category',
        data: days.map(label),
        axisLabel: { color: pal.muted, fontSize: 12, interval: 6 },
        axisLine: { lineStyle: { color: pal.grid } },
      },
      yAxis: {
        type: 'value',
        axisLabel: { color: pal.muted, fontSize: 12, formatter: (v: number) => usdCompact(v) },
        splitLine: { lineStyle: { color: pal.grid } },
      },
      series: [
        {
          name: 'History',
          type: 'bar',
          stack: 'rev',
          data: days.map((d) => hist.find((h) => str(h.day) === d)?.revenue ?? null),
          itemStyle: { color: pal.delta, borderRadius: [2, 2, 0, 0] },
          barWidth: '62%',
        },
        {
          name: 'Today',
          type: 'bar',
          stack: 'rev',
          data: days.map((d) => today.find((h) => str(h.day) === d)?.revenue ?? null),
          itemStyle: { color: pal.live, borderRadius: [2, 2, 0, 0] },
        },
        {
          name: 'Last year',
          type: 'line',
          data: days.map((d) => ly.get(d) ?? null),
          showSymbol: false,
          lineStyle: { color: pal.ly, width: 1.4, type: 'dashed' },
          itemStyle: { color: pal.ly },
        },
      ],
    };
  }, [result, pal]);
  return (
    <Tile
      tile="trend"
      title="Daily revenue, last 30 days"
      sources={
        <>
          <Source kind="delta" label="29 days history" />
          <Source kind="lakebase" label="today, live" />
        </>
      }
      result={result}
      className="h-full"
    >
      <Chart option={option} height={300} />
    </Tile>
  );
}
