/**
 * Volume profile (C-3, docs/16 section 8): volume per price row over a set of bars. An estimate from bars: each
 * bar's volume is spread evenly over its high-low range. Display only; strategies and backtests never use it.
 */
export interface ProfileBar {
  high: number;
  low: number;
  volume: number;
}

export interface ProfileRow {
  low: number;
  high: number;
  volume: number;
}

export interface VolumeProfile {
  rows: ProfileRow[]; // lowest price first
  /** Index of the row with the most volume (point of control). */
  poc: number;
  /** First and last row of the value area: the rows around the point of control holding `valueShare` of the volume. */
  valueLow: number;
  valueHigh: number;
  total: number;
}

export const PROFILE_ROWS = 24;
export const VALUE_SHARE = 0.7;

export function volumeProfile(bars: readonly ProfileBar[], rowCount = PROFILE_ROWS, valueShare = VALUE_SHARE): VolumeProfile | null {
  const used = bars.filter((b) => b.volume > 0 && Number.isFinite(b.high) && Number.isFinite(b.low) && b.high >= b.low);
  if (used.length === 0 || rowCount < 1) return null;
  const bottom = Math.min(...used.map((b) => b.low));
  const top = Math.max(...used.map((b) => b.high));
  const count = top > bottom ? rowCount : 1;
  const step = top > bottom ? (top - bottom) / count : 1;
  const rows: ProfileRow[] = Array.from({ length: count }, (_, i) => ({ low: bottom + i * step, high: bottom + (i + 1) * step, volume: 0 }));
  const rowOf = (price: number) => Math.min(count - 1, Math.max(0, Math.floor((price - bottom) / step)));

  for (const bar of used) {
    if (bar.high === bar.low) {
      rows[rowOf(bar.low)].volume += bar.volume;
      continue;
    }
    const range = bar.high - bar.low;
    for (let i = rowOf(bar.low); i <= rowOf(bar.high); i += 1) {
      const overlap = Math.min(bar.high, rows[i].high) - Math.max(bar.low, rows[i].low);
      if (overlap > 0) rows[i].volume += (bar.volume * overlap) / range;
    }
  }

  const total = rows.reduce((sum, row) => sum + row.volume, 0);
  let poc = 0;
  rows.forEach((row, i) => { if (row.volume > rows[poc].volume) poc = i; });

  // Grow the value area from the point of control one row at a time, taking the larger neighbour (the upper on a tie).
  let valueLow = poc;
  let valueHigh = poc;
  let inside = rows[poc].volume;
  while (inside < total * valueShare && (valueLow > 0 || valueHigh < count - 1)) {
    const above = valueHigh < count - 1 ? rows[valueHigh + 1].volume : -1;
    const below = valueLow > 0 ? rows[valueLow - 1].volume : -1;
    if (above >= below) { valueHigh += 1; inside += above; } else { valueLow -= 1; inside += below; }
  }
  return { rows, poc, valueLow, valueHigh, total };
}
