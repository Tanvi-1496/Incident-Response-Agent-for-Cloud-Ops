// Tree-shaken ECharts build: only what AEGIS uses.
import * as echarts from "echarts/core";
import { LineChart, BarChart, ScatterChart, HeatmapChart } from "echarts/charts";
import {
  GridComponent,
  TooltipComponent,
  AxisPointerComponent,
  MarkAreaComponent,
  MarkLineComponent,
  MarkPointComponent,
  DataZoomComponent,
  LegendComponent,
  VisualMapComponent,
} from "echarts/components";
import { CanvasRenderer } from "echarts/renderers";

echarts.use([
  LineChart, BarChart, ScatterChart, HeatmapChart,
  GridComponent, TooltipComponent, AxisPointerComponent, MarkAreaComponent, MarkLineComponent,
  MarkPointComponent, DataZoomComponent, LegendComponent, VisualMapComponent, CanvasRenderer,
]);

export { echarts };

/** Read a token from CSS so charts follow the active theme (dark or paper). */
export function token(name: string, fallback: string): string {
  if (typeof window === "undefined") return fallback;
  const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return v || fallback;
}

/** Base option shared by all AEGIS charts: neutral axes, mono numerals, restrained tooltip. */
export function baseOption() {
  const ink2 = token("--color-ink-2", "#b8b3a2");
  const ink3 = token("--color-ink-3", "#8c8878");
  const line = token("--color-line", "#3a3d33");
  const surface = token("--color-surface-3", "#272a22");
  const ink = token("--color-ink", "#ede8da");
  return {
    animationDuration: 360,
    textStyle: { fontFamily: "IBM Plex Mono, monospace", color: ink3, fontSize: 11 },
    grid: { left: 48, right: 16, top: 16, bottom: 24, containLabel: false },
    tooltip: {
      trigger: "axis" as const,
      backgroundColor: surface,
      borderColor: line,
      textStyle: { color: ink, fontFamily: "IBM Plex Mono, monospace", fontSize: 11 },
      axisPointer: { type: "line" as const, lineStyle: { color: ink3, type: "dashed" as const } },
    },
    xAxis: {
      type: "time" as const,
      axisLine: { lineStyle: { color: line } },
      axisTick: { show: false },
      axisLabel: { color: ink3, hideOverlap: true },
      splitLine: { show: false },
    },
    yAxis: {
      type: "value" as const,
      axisLine: { show: false },
      axisLabel: { color: ink3 },
      splitLine: { lineStyle: { color: line, opacity: 0.5 } },
    },
    color: [ink2, token("--color-signal", "#c8f25a"), token("--color-copper", "#d08a5c"), ink3],
  };
}
