import { tickAt, timeAt, type HeatView, type Limits } from "./flowHeatmap";

/** Row number, bought and sold in lot steps, and marks. A row covers `size` ticks from row * size. */
export type FootRow = [row: number, buy: number, sell: number, marks: number];

export interface FootBar {
  t: number;
  open: number | null;
  high: number | null;
  low: number | null;
  close: number | null;
  buy: number;
  sell: number;
  trades: number;
  poc: number | null;
  complete: boolean;
  forming: boolean;
  /** Lowest price first; a row that is not listed had no trade. */
  rows: FootRow[];
}

/** Imbalances, as the server marks them (backend/app/orderflow/footprint.py). */
export const MARK = { diagonalBuy: 1, diagonalSell: 2, sameBuy: 4, sameSell: 8, stackedBuy: 16, stackedSell: 32 } as const;

export type ImbalanceKind = "diagonal" | "same" | "off";

/** Which side of a row stands out, and whether it is one of three or more in a row. */
export function standsOut(marks: number, kind: ImbalanceKind): { buy: boolean; sell: boolean; stackedBuy: boolean; stackedSell: boolean } {
  const has = (bit: number) => (marks & bit) !== 0;
  if (kind === "off") return { buy: false, sell: false, stackedBuy: false, stackedSell: false };
  if (kind === "same") return { buy: has(MARK.sameBuy), sell: has(MARK.sameSell), stackedBuy: false, stackedSell: false };
  return { buy: has(MARK.diagonalBuy), sell: has(MARK.diagonalSell), stackedBuy: has(MARK.stackedBuy), stackedSell: has(MARK.stackedSell) };
}

/** Groups of three or more rows next to each other with the same diagonal imbalance. */
export function stacks(bar: FootBar): { side: "buy" | "sell"; from: number; to: number }[] {
  const found: { side: "buy" | "sell"; from: number; to: number }[] = [];
  for (const [side, bit] of [["buy", MARK.stackedBuy], ["sell", MARK.stackedSell]] as const) {
    let open: { side: "buy" | "sell"; from: number; to: number } | null = null;
    for (const [row, , , marks] of bar.rows) {
      if ((marks & bit) === 0) continue;
      if (open !== null && row === open.to + 1) open.to = row;
      else { open = { side, from: row, to: row }; found.push(open); }
    }
  }
  return found;
}

/** The bars on screen, oldest first. */
export class FootStore {
  bars: FootBar[] = [];
  constructor(readonly size: number, readonly intervalMs: number, private readonly limit: number) {}

  clear(): void { this.bars = []; }

  /** New bars are added; a bar that is here already is replaced. */
  add(bars: FootBar[]): void {
    if (bars.length === 0) return;
    const all = new Map(this.bars.map((bar) => [bar.t, bar]));
    for (const bar of bars) all.set(bar.t, bar);
    this.bars = [...all.values()].sort((a, b) => a.t - b.t).slice(-this.limit);
  }

  get last(): FootBar | null { return this.bars[this.bars.length - 1] ?? null; }

  /** The price of now: the last close, also when the newest bar has no trade yet. */
  get price(): number | null {
    for (let i = this.bars.length - 1; i >= 0; i -= 1) if (this.bars[i].close !== null) return this.bars[i].close;
    return null;
  }
}

/** Closest to furthest zoom: from one bar to all, from six price rows to 400. */
export const footLimits = (size: number, intervalMs: number, bars: number): Limits => ({
  minSpan: intervalMs / 1000, maxSpan: (intervalMs / 1000) * bars * 1.2, minHeight: size * 6, maxHeight: size * 400,
});

const COLUMN = 104; // CSS pixels that hold two quantities with room to read them
const ROW = { least: 14, most: 24 };
const FIT = { bars: 8, rows: 36 };

/** A first view in which every number can be read, with the newest bar at the right. */
export function openingView(store: FootStore, w: number, h: number): HeatView {
  const across = Math.max(2, Math.floor(w / COLUMN));
  const span = (across * store.intervalMs) / 1000;
  const seen = store.bars.slice(-across).filter((bar) => bar.high !== null && bar.low !== null);
  const [low, high] = [Math.min(...seen.map((b) => b.low as number)), Math.max(...seen.map((b) => b.high as number))];
  const rows = seen.length === 0 ? 0 : (high - low) / store.size + 4;
  const height = Math.min(h / ROW.least, Math.max(h / ROW.most, rows)) * store.size;
  const price = store.price ?? 0;
  // The whole range when it fits, else around the price.
  const mid = seen.length > 0 && rows * store.size <= height ? (low + high) / 2 : price;
  return { right: rightEdge(store, span), span, mid, height };
}

/** The smallest of `sizes`, from `least` up, with which the last bars fit on one screen. */
export function fittingRow(store: FootStore, sizes: readonly number[], least: number): number {
  const seen = store.bars.slice(-FIT.bars).filter((bar) => bar.high !== null && bar.low !== null);
  const range = Math.max(0, ...seen.map((b) => b.high as number)) - Math.min(...seen.map((b) => b.low as number), Infinity);
  const usable = sizes.filter((size) => size >= least);
  return seen.length === 0 ? least : usable.find((size) => range / size <= FIT.rows) ?? usable[usable.length - 1];
}

const rightEdge = (store: FootStore, span: number) => (store.last?.t ?? 0) + store.intervalMs + span * 15;

/** The newest bar stays at the right; the price is brought back to the middle when it nears an edge. */
export function followBars(view: HeatView, store: FootStore, time: boolean, price: boolean): HeatView {
  const now = store.price;
  if (store.last === null || now === null) return view;
  return {
    ...view,
    right: time ? rightEdge(store, view.span) : view.right,
    mid: price && Math.abs(now - view.mid) > view.height * 0.4 ? now : view.mid,
  };
}

/** The bar and the price row at a point of the plot. */
export function cellAt(store: FootStore, view: HeatView, x: number, y: number, w: number, h: number): { bar: FootBar; row: number; cell: FootRow | null } | null {
  const t = timeAt(view, x, w);
  const bar = store.bars.find((b) => b.t <= t && t < b.t + store.intervalMs);
  if (bar === undefined) return null;
  const row = Math.floor((tickAt(view, y, h) + 0.5) / store.size);
  return { bar, row, cell: bar.rows.find((r) => r[0] === row) ?? null };
}

/** A quantity in a few characters: 0, 0.045, 7.25, 38.1, 412, 1.3k. */
export function shortQty(steps: number, step: number): string {
  const value = steps * step;
  const size = Math.abs(value);
  if (size === 0) return "0";
  if (size >= 999.5) return `${(value / 1000).toFixed(size >= 99_950 ? 0 : 1)}k`;
  return value.toFixed(size >= 99.95 ? 0 : size >= 9.995 ? 1 : size >= 0.0995 ? 2 : 3);
}

export const signedQty = (steps: number, step: number): string => `${steps > 0 ? "+" : steps < 0 ? "−" : ""}${shortQty(Math.abs(steps), step)}`;
