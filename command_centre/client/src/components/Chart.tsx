import { BarChart, LineChart } from 'echarts/charts';
import { GridComponent, LegendComponent, MarkLineComponent, TooltipComponent } from 'echarts/components';
import * as echarts from 'echarts/core';
import { CanvasRenderer } from 'echarts/renderers';
import ReactEChartsCore from 'echarts-for-react/lib/core';
import { useTheme } from 'next-themes';
import { useMemo } from 'react';

echarts.use([LineChart, BarChart, GridComponent, TooltipComponent, LegendComponent, MarkLineComponent, CanvasRenderer]);

const FONT = "'DM Sans', system-ui, sans-serif";

export interface Palette {
  live: string;
  lakebase: string;
  delta: string;
  ly: string;
  text: string;
  muted: string;
  grid: string;
  card: string;
}

/** Chart colours follow the light/dark theme (same tokens as the CSS). */
export function usePalette(): Palette {
  const { resolvedTheme } = useTheme();
  return useMemo(() => {
    const dark = resolvedTheme === 'dark';
    return {
      live: '#FF3621',
      lakebase: dark ? '#2FD39A' : '#00A972',
      delta: dark ? '#5AA9F0' : '#2272B4',
      ly: dark ? '#7D8B93' : '#98A2A8',
      text: dark ? '#E8EEF1' : '#1B3139',
      muted: dark ? '#8C9AA2' : '#5A6670',
      grid: dark ? 'rgba(255,255,255,0.07)' : 'rgba(27,49,57,0.08)',
      card: dark ? '#111D24' : '#FFFFFF',
    };
  }, [resolvedTheme]);
}

export function Chart({ option, height }: { option: echarts.EChartsCoreOption; height: number }) {
  return (
    <ReactEChartsCore
      echarts={echarts}
      option={{ textStyle: { fontFamily: FONT }, ...option }}
      style={{ height, width: '100%' }}
      notMerge={false}
      lazyUpdate
      opts={{ renderer: 'canvas' }}
    />
  );
}
