import type { FlowIndicatorBar, FlowProfile } from "../api/orderflowFeed";
import type { VolumeProfile } from "./volumeProfile";

/** The server's profile in the form the profile drawing takes. Its rows hold only prices that traded. */
export function drawnProfile(profile: FlowProfile): VolumeProfile | null {
  if (profile.rows.length === 0) return null;
  const size = Number(profile.row);
  const rows = profile.rows.map((row) => ({ low: Number(row.price), high: Number(row.price) + size, volume: Number(row.buy) + Number(row.sell) }));
  const at = (price: string | null) => profile.rows.findIndex((row) => row.price === price);
  const top = Number(profile.vah);
  let valueHigh = 0;
  rows.forEach((row, i) => { if (row.low <= top) valueHigh = i; });
  return { rows, poc: at(profile.poc), valueLow: at(profile.val), valueHigh, total: Number(profile.volume) };
}

export interface Range { from: number; to: number }

/**
 * Where the view has to be after new bars came, in bar numbers. The bars have no holes, so a bar's number is its time.
 * At the newest bar the view goes along; otherwise the same times stay on screen.
 */
export function movedRange(view: Range, before: readonly { time: string }[], after: readonly { time: string }[], stepMs: number): Range {
  if (before.length === 0 || after.length === 0) return view;
  const follows = view.to >= before.length - 1;
  const by = follows ? after.length - before.length : Math.round((Date.parse(before[0].time) - Date.parse(after[0].time)) / stepMs);
  return { from: view.from + by, to: view.to + by };
}

/** The times on screen, as whole bars; `to` is null at the newest bar, so the range goes on growing. */
export function timesOnScreen(view: Range, bars: readonly FlowIndicatorBar[], stepMs: number): { from: string; to: string | null } | null {
  const first = Math.max(0, Math.ceil(view.from));
  const last = Math.min(bars.length - 1, Math.floor(view.to));
  if (last < first) return null;
  return { from: bars[first].time, to: last === bars.length - 1 ? null : new Date(Date.parse(bars[last].time) + stepMs).toISOString() };
}

const IST = 5.5 * 3600_000;
/** An instant as the value of a date and time field in Indian time (the way back is `istInputToIso`). */
export const toIstField = (ms: number) => new Date(ms + IST).toISOString().slice(0, 16);

/** How far the price is from a level: "0.35 above", "0.10 below" or "at the price". */
export function away(level: string | null, price: string | null, digits: number): string {
  if (level === null || price === null) return "";
  const gap = Number(level) - Number(price);
  const text = Math.abs(gap).toFixed(digits);
  return Number(text) === 0 ? "at the last price" : `${text} ${gap > 0 ? "above" : "below"} the last price`;
}
