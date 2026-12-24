import type { HistogramData, LineData, Time, WhitespaceData } from "lightweight-charts";
import type { ChartTimeframe, IndicatorRow, IndicatorResponse } from "../api/types";
import { type Bar, timeframeSeconds, toUtcSeconds } from "./candles";

export type LinePoint = LineData<Time> | WhitespaceData<Time>;
export type HistogramPoint = HistogramData<Time> | WhitespaceData<Time>;

/** A line drawn on the price pane. */
export interface OverlayLine {
  key: string;
  title: string;
  color: string;
  data: LinePoint[];
  /** Drawn dashed (a line that has been broken, dropped or used). */
  dashed?: boolean;
}

export type PaneLine =
  | ({ kind: "line" } & OverlayLine)
  | { kind: "histogram"; key: string; title: string; data: HistogramPoint[] };

/** Oscillator pane below the price chart. */
export interface PaneSpec {
  /** Stable key when several panes are shown (one per indicator instance). */
  id?: string;
  title: string;
  /** Horizontal reference levels (e.g. RSI 30 / 70). */
  levels: number[];
  lines: PaneLine[];
}

export interface OverlayDef {
  id: string;
  label: string;
  name: "EMA" | "SMA" | "VWAP";
  query: Record<string, string>;
  color: string;
}

export interface PaneDef {
  id: "RSI" | "MACD" | "ATR";
  label: string;
  name: "RSI" | "MACD" | "ATR";
  query: Record<string, string>;
  levels: number[];
}

/** Overlays drawn on the price pane. Defaults match the server's defaults (docs/06). */
export const OVERLAYS: OverlayDef[] = [
  { id: "EMA20", label: "EMA 20", name: "EMA", query: { period: "20" }, color: "--text" },
  { id: "SMA50", label: "SMA 50", name: "SMA", query: { period: "50" }, color: "--muted" },
  { id: "VWAP", label: "VWAP", name: "VWAP", query: {}, color: "--text" },
];

/** At most one oscillator pane is shown at a time. */
export const PANES: PaneDef[] = [
  { id: "RSI", label: "RSI 14", name: "RSI", query: { period: "14" }, levels: [30, 70] },
  {
    id: "MACD",
    label: "MACD 12/26/9",
    name: "MACD",
    query: { fast: "12", slow: "26", signal: "9" },
    levels: [],
  },
  { id: "ATR", label: "ATR 14", name: "ATR", query: { period: "14" }, levels: [] },
];

const UP = "--up";
const DOWN = "--down";

/**
 * Map an indicator series onto the chart's bars. Every bar gets a point, so all series share
 * the same time scale; bars without a value (warm-up) become whitespace.
 */
export function alignSeries(rows: IndicatorRow[], bars: Bar[]): LinePoint[] {
  const byTime = new Map<number, number>();
  for (const [ts, value] of rows) {
    if (value !== null) {
      byTime.set(toUtcSeconds(ts), Number(value));
    }
  }
  return bars.map((bar): LinePoint => {
    const value = byTime.get(bar.time);
    return value === undefined ? { time: bar.time } : { time: bar.time, value };
  });
}

/**
 * Map a higher-timeframe series onto `bars`. A higher bar counts only once it has closed
 * (its open + its length is at or before the chart bar), so no value is shown early.
 */
export function alignHigherSeries(rows: IndicatorRow[], bars: Bar[], htfSeconds: number): LinePoint[] {
  const closed = rows.map(([ts, value]) => ({ closesAt: toUtcSeconds(ts) + htfSeconds, value }));
  let next = 0;
  let latest: string | null = null;
  return bars.map((bar): LinePoint => {
    while (next < closed.length && closed[next].closesAt <= bar.time) {
      latest = closed[next].value;
      next++;
    }
    return latest === null ? { time: bar.time } : { time: bar.time, value: Number(latest) };
  });
}

/** Histogram variant of `alignSeries`; positive bars are green and negative bars red. */
export function alignHistogram(rows: IndicatorRow[], bars: Bar[]): HistogramPoint[] {
  return alignSeries(rows, bars).map((point): HistogramPoint => {
    if (!("value" in point)) {
      return point;
    }
    return { time: point.time, value: point.value, color: point.value >= 0 ? UP : DOWN };
  });
}

/**
 * Price-pane overlays for the enabled ids, aligned to `bars`. An overlay on a higher timeframe
 * than `chartTimeframe` uses completed bars; lower timeframes are skipped.
 */
export function buildOverlays(
  enabled: string[],
  responses: Record<string, IndicatorResponse>,
  bars: Bar[],
  chartTimeframe?: ChartTimeframe,
): OverlayLine[] {
  const lines: OverlayLine[] = [];
  for (const def of OVERLAYS) {
    const response = responses[def.id];
    if (!enabled.includes(def.id) || !response) {
      continue;
    }
    const column = Object.values(response.series)[0] ?? [];
    if (!chartTimeframe || response.timeframe === chartTimeframe) {
      lines.push({ key: def.id, title: def.label, color: def.color, data: alignSeries(column, bars) });
      continue;
    }
    const seconds = timeframeSeconds(response.timeframe);
    if (seconds <= timeframeSeconds(chartTimeframe)) {
      continue;
    }
    lines.push({
      key: def.id,
      title: `${def.label} ${response.timeframe}`,
      color: def.color,
      data: alignHigherSeries(column, bars, seconds),
    });
  }
  return lines;
}

/** Oscillator pane for the chosen indicator, or `null` when none is selected. */
export function buildPane(
  paneId: PaneDef["id"] | null,
  response: IndicatorResponse | undefined,
  bars: Bar[],
): PaneSpec | null {
  const def = PANES.find((p) => p.id === paneId);
  if (!def || !response) {
    return null;
  }
  const series = response.series;
  if (def.id === "MACD") {
    return {
      title: def.label,
      levels: def.levels,
      lines: [
        { kind: "histogram", key: "histogram", title: "Histogram", data: alignHistogram(series.histogram ?? [], bars) },
        { kind: "line", key: "macd", title: "MACD", color: "--text", data: alignSeries(series.macd ?? [], bars) },
        { kind: "line", key: "signal", title: "Signal", color: "--muted", data: alignSeries(series.signal ?? [], bars) },
      ],
    };
  }
  const column = series.value ?? [];
  const color = def.id === "RSI" ? "--text" : "--muted";
  return {
    title: def.label,
    levels: def.levels,
    lines: [{ kind: "line", key: def.id, title: def.label, color, data: alignSeries(column, bars) }],
  };
}
