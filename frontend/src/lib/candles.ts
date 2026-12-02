import type { UTCTimestamp } from "lightweight-charts";
import type { CandleRow, Timeframe } from "../api/types";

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

/** Union of two bar lists by time; `incoming` wins on overlap. */
export function mergeBars(existing: Bar[], incoming: Bar[]): Bar[] {
  const byTime = new Map<number, Bar>();
  for (const bar of existing) {
    byTime.set(bar.time, bar);
  }
  for (const bar of incoming) {
    byTime.set(bar.time, bar);
  }
  return [...byTime.values()].sort((a, b) => a.time - b.time);
}

/** Forex (MT5) timeframes use the broker's names; "1d" and "D1" are the only daily ones. */
export function isIntraday(timeframe: Timeframe | "M1" | "M5" | "M15" | "M30" | "H1" | "H4" | "D1"): boolean {
  return timeframe !== "1d" && timeframe !== "D1";
}

const TIMEFRAME_SECONDS: Record<Timeframe, number> = {
  "1m": 60,
  "3m": 180,
  "5m": 300,
  "15m": 900,
  "30m": 1800,
  "60m": 3600,
  "1d": 86400,
};

/** Length of one bar in seconds. */
export function timeframeSeconds(timeframe: Timeframe): number {
  return TIMEFRAME_SECONDS[timeframe];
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
