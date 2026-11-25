import type { Bar } from "./candles";

/** Playback speeds offered in the replay bar. 1x advances one bar per second. */
export const REPLAY_SPEEDS = [0.25, 0.5, 1, 2, 5, 10] as const;
export type ReplaySpeed = (typeof REPLAY_SPEEDS)[number];

/** Delay between auto-played bars at the given speed. */
export function replayIntervalMs(speed: number): number {
  return Math.round(1000 / speed);
}

/**
 * Drop the newest bar. Replay keeps only bars at or before the cursor, so stepping back
 * never reveals anything the user has not already seen. At least one bar is kept.
 */
export function stepBackBars(bars: Bar[]): Bar[] {
  return bars.length > 1 ? bars.slice(0, -1) : bars;
}

/** UTC ISO string for the first instant after `time` (UTC seconds), for a `from` query. */
export function nextBarFromIso(time: number): string {
  return new Date((time + 1) * 1000).toISOString();
}
