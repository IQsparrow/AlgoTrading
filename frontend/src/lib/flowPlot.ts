/** Geometry of the delta screen: price, delta and CVD in three plots over the same bars. */

export interface PlotBar {
  close: string | null;
  delta: string;
  cvd: string;
  /** False when trades are missing in the bar or the feed did not cover all of it. */
  complete: boolean;
}

export interface LinePlot { points: string; low: number; high: number; zeroY: number | null }

export interface FlowPlot {
  /** Width of one bar's slot. */
  step: number;
  price: LinePlot;
  delta: { columns: { index: number; x: number; y: number; width: number; height: number; up: boolean }[]; peak: number; zeroY: number };
  cvd: LinePlot;
  /** Runs of incomplete bars, as x and width. */
  partial: { x: number; width: number }[];
}

/** Fewer bars than this keep their normal width instead of filling the plot. */
const MIN_SLOTS = 40;
const PAD = 4;

function line(values: (number | null)[], step: number, height: number, withZero: boolean): LinePlot {
  const known = values.filter((v): v is number => v !== null);
  if (known.length === 0) return { points: "", low: 0, high: 0, zeroY: null };
  const low = Math.min(...known, ...(withZero ? [0] : []));
  const high = Math.max(...known, ...(withZero ? [0] : []));
  const y = (v: number) => (high === low ? height / 2 : PAD + ((high - v) / (high - low)) * (height - 2 * PAD));
  const at = (slot: number, v: number) => `${(slot * step).toFixed(1)},${y(v).toFixed(1)}`;
  // One value alone is drawn as wide as its bar: a line of one point would be invisible.
  const points = values.flatMap((v, i) => (v === null ? [] : known.length === 1 ? [at(i, v), at(i + 1, v)] : [at(i + 0.5, v)]));
  return { points: points.join(" "), low, high, zeroY: withZero ? y(0) : null };
}

export function flowPlot(bars: PlotBar[], width: number, height: number): FlowPlot {
  const step = width / Math.max(bars.length, MIN_SLOTS);
  // A bar without a trade has no close: the price stands where the last trade left it.
  let last: number | null = null;
  const closes = bars.map((bar) => (last = bar.close === null ? last : Number(bar.close)));

  const deltas = bars.map((bar) => Number(bar.delta));
  const peak = Math.max(0, ...deltas.map(Math.abs));
  const zeroY = height / 2;
  const columns = deltas.flatMap((delta, index) => {
    if (delta === 0) return [];
    const size = Math.max(1, (Math.abs(delta) / peak) * (zeroY - PAD));
    return [{ index, x: (index + 0.15) * step, y: delta > 0 ? zeroY - size : zeroY, width: step * 0.7, height: size, up: delta > 0 }];
  });

  const partial: FlowPlot["partial"] = [];
  bars.forEach((bar, i) => {
    if (bar.complete) return;
    const run = partial[partial.length - 1];
    if (run !== undefined && !bars[i - 1].complete) run.width += step;
    else partial.push({ x: i * step, width: step });
  });
  return {
    step, partial, delta: { columns, peak, zeroY },
    price: line(closes, step, height, false),
    cvd: line(bars.map((bar) => Number(bar.cvd)), step, height, true),
  };
}

/** The bar under a horizontal position (0 to 1 of the plot's width), or null beyond the last one. */
export function barAt(share: number, count: number): number | null {
  const index = Math.floor(share * Math.max(count, MIN_SLOTS));
  return index >= 0 && index < count ? index : null;
}
