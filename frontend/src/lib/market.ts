import type { Timeframe } from "../api/types";
import { formatIst, type Bar } from "./candles";

/** Display label for a timeframe value (60m is shown as 1H, 1d as 1D). */
export function timeframeLabel(tf: Timeframe): string {
  if (tf === "60m") {
    return "1H";
  }
  if (tf === "1d") {
    return "1D";
  }
  return tf;
}

/** Percent change of `close` versus `previousClose`. Null when there is no usable reference. */
export function changePercent(close: number, previousClose: number | null | undefined): number | null {
  if (previousClose === null || previousClose === undefined || previousClose === 0) {
    return null;
  }
  return ((close - previousClose) / previousClose) * 100;
}

export function formatChange(pct: number | null): string {
  if (pct === null) {
    return "--";
  }
  const sign = pct > 0 ? "+" : "";
  return `${sign}${pct.toFixed(2)}%`;
}

export function formatPrice(value: number): string {
  return value.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

export function formatVolume(value: number): string {
  return value.toLocaleString("en-IN", { maximumFractionDigits: 0 });
}

/** Query string for the instrument list (search text and segment filter). */
export function instrumentsUrl(query: string, segment: string, limit = 200): string {
  const params = new URLSearchParams({ limit: String(limit) });
  const text = query.trim();
  if (text) {
    params.set("q", text);
  }
  if (segment !== "ALL") {
    params.set("segment", segment);
  }
  return `/api/v1/instruments?${params.toString()}`;
}

/** Badge text for the data sources returned by the live endpoint. */
export function sourceLabel(sources: string[]): { label: string; synthetic: boolean } {
  if (sources.length === 0) {
    return { label: "NO DATA", synthetic: false };
  }
  if (sources.includes("synthetic")) {
    return {
      label: sources.length === 1 ? "SYNTHETIC" : "MIXED (SYNTHETIC)",
      synthetic: true,
    };
  }
  return { label: sources.join(" + ").toUpperCase(), synthetic: false };
}

/** Human-readable IST time for an ISO-8601 instant from the API. */
export function formatAsOf(iso: string): string {
  const ms = Date.parse(iso);
  if (Number.isNaN(ms)) {
    return "--";
  }
  return formatIst(Math.floor(ms / 1000), true);
}

export interface Legend {
  time: number;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
  changePct: number | null;
}

/** OHLCV summary for the bar at `time` (or the last bar when `time` is null). Change is versus the previous bar's close. */
export function legendAt(bars: Bar[], time: number | null): Legend | null {
  if (bars.length === 0) {
    return null;
  }
  const index = time === null ? bars.length - 1 : bars.findIndex((b) => b.time === time);
  if (index < 0) {
    return null;
  }
  const bar = bars[index];
  const previousClose = index > 0 ? bars[index - 1].close : null;
  return {
    time: bar.time,
    open: bar.open,
    high: bar.high,
    low: bar.low,
    close: bar.close,
    volume: bar.volume,
    changePct: changePercent(bar.close, previousClose),
  };
}
