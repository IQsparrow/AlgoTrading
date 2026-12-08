import type { Bar } from "./candles";

/**
 * How a new bar list differs from the one a chart series already holds.
 * - "none": nothing to draw.
 * - "update": the same series with its last bar changed and/or new bars after it; `bars` are drawn one by
 *   one with series.update(), oldest first.
 * - "reset": anything else (first load, another instrument or timeframe, an older page, a replay step back):
 *   the whole series is set again.
 */
export type BarChange = { kind: "none" } | { kind: "update"; bars: Bar[] } | { kind: "reset" };

/** A live poll rarely brings more than this many new bars at once; more is treated as a reload. */
export const MAX_APPENDED_BARS = 50;

function sameBar(a: Bar, b: Bar): boolean {
  return a === b || (a.time === b.time && a.open === b.open && a.high === b.high && a.low === b.low && a.close === b.close && a.volume === b.volume);
}

export function barChange(prev: readonly Bar[], next: readonly Bar[]): BarChange {
  if (prev === next) return { kind: "none" };
  if (prev.length === 0 || next.length === 0) return next.length === 0 && prev.length === 0 ? { kind: "none" } : { kind: "reset" };
  if (next.length < prev.length || next.length - prev.length > MAX_APPENDED_BARS) return { kind: "reset" };
  const lastOld = prev.length - 1;
  if (next[0].time !== prev[0].time || next[lastOld].time !== prev[lastOld].time) return { kind: "reset" };
  // Every bar before the last old one must be as it was: series.update() can only touch the newest bar.
  for (let i = lastOld - 1; i >= 0; i -= 1) {
    if (!sameBar(prev[i], next[i])) return { kind: "reset" };
  }
  const tail = next.slice(lastOld);
  if (tail.length === 1 && sameBar(prev[lastOld], tail[0])) return { kind: "none" };
  return { kind: "update", bars: tail };
}

/** True when two line series hold the same points, so a chart need not set them again. */
export function samePoints<T extends { time: unknown }>(a: readonly T[] | undefined, b: readonly T[]): boolean {
  if (a === b) return true;
  if (!a || a.length !== b.length) return false;
  for (let i = 0; i < a.length; i += 1) {
    const x = a[i] as Record<string, unknown>;
    const y = b[i] as Record<string, unknown>;
    if (x === y) continue;
    if (x.time !== y.time || x.value !== y.value || x.color !== y.color) return false;
  }
  return true;
}

/** Index of the newest bar at or before `time`, or -1 (binary search). */
export function indexAtOrBefore(bars: readonly Bar[], time: number): number {
  let lo = 0;
  let hi = bars.length - 1;
  let found = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (bars[mid].time <= time) {
      found = mid;
      lo = mid + 1;
    } else {
      hi = mid - 1;
    }
  }
  return found;
}
