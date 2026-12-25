import type { UTCTimestamp } from "lightweight-charts";
import type { CandleRow, ChartTimeframe } from "../api/types";
import { chartTimeframeSeconds, isIntradayTimeframe } from "./chartTimeframes";

export interface Bar {
  time: UTCTimestamp;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
  closeText?: string;
  /** The API's own prices as text, when the source has them (broker bars), so a legend never re-formats a float. */
  texts?: { open: string; high: string; low: string; close: string };
  /** A candle built from live quotes that has not closed. Display only; never used for indicators. */
  forming?: boolean;
}

const IST_TIME_ZONE = "Asia/Kolkata";
const IST_OFFSET = "+05:30";

const dateFormat = new Intl.DateTimeFormat("en-IN", {
  timeZone: IST_TIME_ZONE,
  day: "2-digit",
  month: "short",
  year: "numeric",
});

const clockFormat = new Intl.DateTimeFormat("en-GB", {
  timeZone: IST_TIME_ZONE,
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
});

/** ISO-8601 instant to UTC epoch seconds (the time unit Lightweight Charts uses). */
export function toUtcSeconds(iso: string): UTCTimestamp {
  const ms = Date.parse(iso);
  if (Number.isNaN(ms)) {
    throw new Error(`invalid timestamp: ${iso}`);
  }
  return Math.floor(ms / 1000) as UTCTimestamp;
}

/**
 * API rows to chart bars, sorted ascending and unique by time (last row wins).
 * Prices become numbers for rendering only; no money arithmetic happens on the client.
 */
export function toBars(rows: CandleRow[]): Bar[] {
  const byTime = new Map<number, Bar>();
  for (const [ts, open, high, low, close, volume] of rows) {
    const time = toUtcSeconds(ts);
    byTime.set(time, {
      time,
      open: Number(open),
      high: Number(high),
      low: Number(low),
      close: Number(close),
      volume: Number(volume),
    });
  }
  return [...byTime.values()].sort((a, b) => a.time - b.time);
}

/** Most bars one chart series keeps in memory. At the cap the oldest bars go and older history is not loaded. */
export const MAX_SERIES_BARS = 50_000;

/** True when the list is ascending with no repeated time. */
function ascending(bars: readonly Bar[]): boolean {
  for (let i = 1; i < bars.length; i += 1) if (bars[i].time <= bars[i - 1].time) return false;
  return true;
}

/** First index whose time is at least `time` (binary search on an ascending list). */
function lowerBound(bars: readonly Bar[], time: number): number {
  let lo = 0;
  let hi = bars.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (bars[mid].time < time) lo = mid + 1;
    else hi = mid;
  }
  return lo;
}

/**
 * Union of two bar lists by time; `incoming` wins on overlap. Both lists are ascending, so only the part
 * of `existing` that `incoming` overlaps is walked: a live poll that touches the last few bars costs a
 * copy, never a sort of the whole series. The newest `cap` bars are kept.
 */
export function mergeBars(existing: Bar[], incoming: Bar[], cap: number = MAX_SERIES_BARS): Bar[] {
  if (incoming.length === 0) return existing.length > cap ? existing.slice(-cap) : existing;
  let add = incoming;
  if (!ascending(add)) {
    const byTime = new Map<number, Bar>();
    for (const bar of add) byTime.set(bar.time, bar);
    add = [...byTime.values()].sort((a, b) => a.time - b.time);
  }
  const lo = lowerBound(existing, add[0].time);
  const hi = lowerBound(existing, add[add.length - 1].time + 1);
  const merged: Bar[] = existing.slice(0, lo);
  let i = lo;
  let j = 0;
  while (i < hi || j < add.length) {
    if (j >= add.length || (i < hi && existing[i].time < add[j].time)) {
      merged.push(existing[i]);
      i += 1;
    } else {
      if (i < hi && existing[i].time === add[j].time) i += 1;
      merged.push(add[j]);
      j += 1;
    }
  }
  for (let k = hi; k < existing.length; k += 1) merged.push(existing[k]);
  return merged.length > cap ? merged.slice(merged.length - cap) : merged;
}

/** True when a series holds as many bars as it may: older history is then not loaded. */
export function atBarCap(bars: readonly Bar[], cap: number = MAX_SERIES_BARS): boolean {
  return bars.length >= cap;
}

/** The note a chart shows once its series is at the cap. */
export const BAR_CAP_NOTE = `Bar limit reached (${MAX_SERIES_BARS.toLocaleString("en-US")} bars): older bars are not loaded.`;

/** Forex (MT5) timeframes use the broker's names; "1d" and "D1" are the only daily ones. */
export function isIntraday(timeframe: ChartTimeframe | "M1" | "M5" | "M15" | "M30" | "H1" | "H4" | "D1"): boolean {
  return isIntradayTimeframe(timeframe);
}

/** Length of one bar in seconds (a month counts as 30 days). */
export function timeframeSeconds(timeframe: ChartTimeframe): number {
  return chartTimeframeSeconds(timeframe);
}

/** Crosshair label in IST. Daily bars carry no clock time. */
export function formatIst(time: number, intraday: boolean): string {
  const date = new Date(time * 1000);
  const day = dateFormat.format(date);
  return intraday ? `${day}, ${clockFormat.format(date)} IST` : `${day} IST`;
}

/** Axis tick label in IST: clock time for intraday, date for daily. */
export function formatAxisTime(time: number, intraday: boolean): string {
  const date = new Date(time * 1000);
  return intraday ? clockFormat.format(date) : dateFormat.format(date);
}

/** Start of an IST calendar day ("YYYY-MM-DD") as an offset-aware ISO string. */
export function istDateStartIso(date: string): string {
  return `${date}T00:00:00${IST_OFFSET}`;
}

/** End of an IST calendar day ("YYYY-MM-DD") as an offset-aware ISO string. */
export function istDateEndIso(date: string): string {
  return `${date}T23:59:59${IST_OFFSET}`;
}

/**
 * Whether a chart following the newest bar has to move when new data arrives. Space opened to the right of
 * that bar (a pan, or room made for a position drawing) is kept while the bar is still well inside the view.
 */
export function needsScrollToNewest(range: { from: number; to: number } | null, last: number): boolean {
  if (!range) return true;
  return range.to < last || last < range.from + (range.to - range.from) / 4;
}
