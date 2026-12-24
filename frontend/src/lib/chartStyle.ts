import type { Bar } from "./candles";

/** How the price pane draws bars (C-2, D131). Display only: fills, backtests and indicators use real prices. */
export const CHART_TYPES = ["candles", "hollow", "heikin", "bars", "line", "area", "baseline"] as const;
export type ChartType = (typeof CHART_TYPES)[number];

export const SCALE_MODES = ["normal", "log", "percent"] as const;
export type ScaleMode = (typeof SCALE_MODES)[number];

export interface ChartStyle {
  type: ChartType;
  scale: ScaleMode;
  invert: boolean;
  /** Volume by price over the bars on screen (C-3). */
  volumeProfile: boolean;
}

export const DEFAULT_STYLE: ChartStyle = { type: "candles", scale: "normal", invert: false, volumeProfile: false };

export const CHART_TYPE_LABELS: Record<ChartType, string> = {
  candles: "Candles",
  hollow: "Hollow candles",
  heikin: "Heikin Ashi",
  bars: "OHLC bars",
  line: "Line",
  area: "Area",
  baseline: "Baseline",
};

export const SCALE_LABELS: Record<ScaleMode, string> = {
  normal: "Normal",
  log: "Logarithmic",
  percent: "Percent",
};

/** Candles, hollow candles and Heikin Ashi draw on the candle series; the others draw a series on top of it. */
export function usesCandleSeries(type: ChartType): boolean {
  return type === "candles" || type === "hollow" || type === "heikin";
}

export function isChartStyle(value: unknown): value is ChartStyle {
  if (typeof value !== "object" || value === null) return false;
  const v = value as Partial<ChartStyle>;
  return (CHART_TYPES as readonly unknown[]).includes(v.type) && (SCALE_MODES as readonly unknown[]).includes(v.scale) && typeof v.invert === "boolean"
    && typeof v.volumeProfile === "boolean";
}

/** A saved style, or the default. A style saved before a setting existed keeps its values and takes that setting's default. */
export function readChartStyle(value: unknown): ChartStyle {
  if (typeof value !== "object" || value === null) return DEFAULT_STYLE;
  const merged = { ...DEFAULT_STYLE, ...(value as object) };
  return isChartStyle(merged) ? { type: merged.type, scale: merged.scale, invert: merged.invert, volumeProfile: merged.volumeProfile } : DEFAULT_STYLE;
}

/**
 * Heikin Ashi bars from real bars, same times. HA close = (O + H + L + C) / 4; HA open = average of the previous
 * HA open and close (the first uses the real open and close); HA high and low include the HA open and close.
 * Numbers are for drawing only; the real price texts are dropped so a legend never shows HA values as real ones.
 */
export function heikinAshi(bars: readonly Bar[]): Bar[] {
  const out: Bar[] = [];
  let prevOpen = 0;
  let prevClose = 0;
  bars.forEach((bar, i) => {
    const close = (bar.open + bar.high + bar.low + bar.close) / 4;
    const open = i === 0 ? (bar.open + bar.close) / 2 : (prevOpen + prevClose) / 2;
    out.push({
      time: bar.time,
      open,
      high: Math.max(bar.high, open, close),
      low: Math.min(bar.low, open, close),
      close,
      volume: bar.volume,
      forming: bar.forming,
    });
    prevOpen = open;
    prevClose = close;
  });
  return out;
}
