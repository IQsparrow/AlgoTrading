/**
 * The heatmap's data and geometry, without any drawing. Prices are whole ticks, quantities whole lot steps and
 * times UTC milliseconds, as the server sends them. A price row `n` of `row` ticks covers ticks n*row to (n+1)*row-1.
 */

export interface HeatColumn {
  /** Start of the second the column stands for; the book is the one at its end. */
  t: number;
  /** First price row in `cells`. A row outside them is unknown, a zero inside means nothing rested there. */
  first: number;
  cells: Uint32Array;
  bid: number;
  ask: number;
  /** Last traded price at the end of the second, and whether the feed had been quiet for so long that the book may be old. Only from a feed that says so. */
  last?: number | null;
  stale?: boolean;
}

/** What was traded in one second and one price row. */
export interface Bubble { row: number; buy: number; sell: number }

/** [trade id, time, price tick, lot steps, 1 for an aggressive buyer or -1 for a seller] */
export type TradeRow = [number, number, number, number, 1 | -1];

/** What a feed sends of its heatmap: `first` replaces what was shown, `last` is false while more of the past follows. */
export interface HeatPart { first: boolean; last: boolean; best: [number, number] | null; columns: HeatColumn[]; trades: TradeRow[] }

export class HeatStore {
  columns: HeatColumn[] = [];
  bubbles = new Map<number, Bubble[]>();
  /** Goes up with every change, so a drawing knows when it is out of date. */
  version = 0;
  readonly row: number;
  private readonly keepMs: number;

  constructor(row: number, minutes: number) {
    this.row = row;
    this.keepMs = minutes * 60_000;
  }

  clear(): void {
    this.columns = [];
    this.bubbles.clear();
    this.version += 1;
  }

  add(columns: HeatColumn[], trades: TradeRow[]): void {
    if (columns.length === 0 && trades.length === 0) return;
    for (const column of columns) {
      const last = this.columns[this.columns.length - 1];
      if (last === undefined || column.t > last.t) this.columns.push(column);
    }
    for (const [, at, price, qty, side] of trades) {
      const second = Math.floor(at / 1000) * 1000;
      const row = Math.floor(price / this.row);
      let list = this.bubbles.get(second);
      if (list === undefined) this.bubbles.set(second, (list = []));
      let bubble = list.find((b) => b.row === row);
      if (bubble === undefined) list.push((bubble = { row, buy: 0, sell: 0 }));
      if (side === 1) bubble.buy += qty;
      else bubble.sell += qty;
    }
    const newest = this.columns[this.columns.length - 1];
    if (newest !== undefined) {
      const limit = newest.t - this.keepMs;
      const drop = this.columns.findIndex((c) => c.t > limit);
      if (drop > 0) this.columns.splice(0, drop);
      for (const second of this.bubbles.keys()) if (second <= limit) this.bubbles.delete(second);
    }
    this.version += 1;
  }

  get last(): HeatColumn | null {
    return this.columns[this.columns.length - 1] ?? null;
  }

  columnAt(t: number): HeatColumn | null {
    const second = Math.floor(t / 1000) * 1000;
    const i = firstFrom(this.columns, second);
    return this.columns[i]?.t === second ? this.columns[i] : null;
  }
}

/** Index of the first column at or after `t`. */
export function firstFrom(columns: HeatColumn[], t: number): number {
  let low = 0;
  let high = columns.length;
  while (low < high) {
    const mid = (low + high) >> 1;
    if (columns[mid].t < t) low = mid + 1;
    else high = mid;
  }
  return low;
}

// --- the part on screen ---------------------------------------------------------------------------

export interface HeatView {
  /** Time at the right edge, in ms. */
  right: number;
  /** Seconds across. */
  span: number;
  /** Price tick at the middle. */
  mid: number;
  /** Price ticks from bottom to top. */
  height: number;
}

export interface Limits { minSpan: number; maxSpan: number; minHeight: number; maxHeight: number }

const clamp = (v: number, low: number, high: number) => Math.min(high, Math.max(low, v));

export const xOf = (view: HeatView, t: number, width: number) => width * (1 - (view.right - t) / (view.span * 1000));
export const yOf = (view: Pick<HeatView, "mid" | "height">, tick: number, height: number) => height * (0.5 - (tick - view.mid) / view.height);
export const timeAt = (view: HeatView, x: number, width: number) => view.right - (1 - x / width) * view.span * 1000;
export const tickAt = (view: HeatView, y: number, height: number) => view.mid + (0.5 - y / height) * view.height;

/** Zoom by a factor (below 1 is closer), keeping the point at the shares `ax`, `ay` of the plot where it is. */
export function zoom(view: HeatView, time: number, price: number, ax: number, ay: number, limits: Limits): HeatView {
  const span = clamp(view.span * time, limits.minSpan, limits.maxSpan);
  const height = clamp(view.height * price, limits.minHeight, limits.maxHeight);
  return {
    span, height,
    right: view.right + (1 - ax) * (span - view.span) * 1000,
    mid: view.mid - (0.5 - ay) * (height - view.height),
  };
}

/** Seconds to show while nobody has zoomed: what is loaded, from one to five minutes. */
export function openingSpan(store: HeatStore): number {
  const [first, last] = [store.columns[0], store.last];
  return first === undefined || last === null ? 300 : clamp(((last.t - first.t) / 1000 + 1) * 1.05, 60, 300);
}

/** The view of the newest second. The price moves back to the middle only once it leaves the middle half. */
export function follow(view: HeatView, store: HeatStore, time: boolean, price: boolean): HeatView {
  const last = store.last;
  if (last === null) return view;
  const best = (last.bid + last.ask) / 2;
  const off = Math.abs(best - view.mid) > view.height / 4;
  return {
    ...view,
    right: time ? last.t + 1000 + view.span * 30 : view.right,
    mid: price && off ? best : view.mid,
  };
}

// --- colour scale ---------------------------------------------------------------------------------

/** Quantities are sorted into 1,024 classes about 3% wide, so one table serves every scale and percentile. */
const CLASSES = 1024;
const MAX_QTY = 2 ** 32 - 1;

export function classOf(qty: number): number {
  if (qty <= 0) return 0;
  const zeros = Math.clz32(qty);
  return ((31 - zeros) << 5) | ((qty << zeros << 1) >>> 27);
}

/** The smallest quantity of a class. */
export function classStart(index: number): number {
  return 2 ** (index >> 5) * (1 + (index & 31) / 32);
}

export type ScaleKind = "p99" | "p95" | "log";
export interface Scale { kind: ScaleKind; low: number; high: number }

/** Counts the cells that hold something, in at most `take` columns spread over the store. */
export function scaleOf(store: HeatStore, kind: ScaleKind, take = 120): Scale {
  const counts = new Uint32Array(CLASSES);
  let total = 0;
  const step = Math.max(1, Math.floor(store.columns.length / take));
  for (let c = store.columns.length - 1; c >= 0; c -= step) {
    for (const qty of store.columns[c].cells) {
      if (qty === 0) continue;
      counts[classOf(qty)] += 1;
      total += 1;
    }
  }
  if (total === 0) return { kind, low: 0, high: 1 };
  const at = (share: number) => {
    let left = Math.ceil(total * share);
    for (let i = 0; i < CLASSES; i += 1) if ((left -= counts[i]) <= 0) return classStart(i);
    return classStart(CLASSES - 1);
  };
  const high = at(kind === "p95" ? 0.95 : kind === "p99" ? 0.99 : 0.999);
  return { kind, low: kind === "log" ? Math.min(at(0.5), high / 2) : 0, high };
}

/** 0 (nothing) to 1 (at or above the top of the scale). */
export function strength(qty: number, { kind, low, high }: Scale): number {
  if (qty <= 0) return 0;
  const share = kind === "log" ? Math.log(qty / low) / Math.log(high / low) : qty / high;
  return clamp(share, 0, 1);
}

export type Rgb = [number, number, number];

/** One packed colour for every class, through the stops from nothing to the top. Class 0 also holds quantity 0. Quantities below `least` get the colour of nothing. */
export function colourTable(scale: Scale, stops: Rgb[], least = 0): Uint32Array {
  const table = new Uint32Array(CLASSES);
  const from0 = Math.max(1, classOf(least));
  for (let i = 0; i < CLASSES; i += 1) {
    const at = (i < from0 ? 0 : strength(classStart(i), scale)) * (stops.length - 1);
    const from = Math.min(Math.floor(at), stops.length - 2);
    const mix = (k: number) => Math.round(stops[from][k] + (stops[from + 1][k] - stops[from][k]) * (at - from));
    table[i] = ((255 << 24) | (mix(2) << 16) | (mix(1) << 8) | mix(0)) >>> 0;
  }
  return table;
}

// --- the picture ----------------------------------------------------------------------------------

export interface Raster {
  pixels: Uint32Array;
  cols: number;
  rows: number;
  /** Time at the left edge and ms for each pixel column. */
  left: number;
  colMs: number;
  /** Price tick at the top edge and ticks for each pixel row. */
  top: number;
  rowTicks: number;
}

/**
 * One pixel for each cell in view; unknown cells stay transparent. When more cells than screen pixels are in view,
 * neighbours share a pixel and the largest one shows, so a big order never disappears by zooming out.
 * With a table for the asks, the rows from the best ask up take their colour from that one.
 */
export function raster(store: HeatStore, view: HeatView, width: number, height: number, table: Uint32Array, asks?: Uint32Array): Raster {
  const groupX = Math.max(1, Math.ceil(view.span / Math.max(1, width)));
  const groupY = Math.max(1, Math.ceil(view.height / store.row / Math.max(1, height)));
  const colMs = groupX * 1000;
  const rowTicks = groupY * store.row;
  const left = Math.floor((view.right - view.span * 1000) / colMs) * colMs;
  const cols = Math.ceil((view.right - left) / colMs);
  const bottomRow = Math.floor((view.mid - view.height / 2 + 0.5) / rowTicks);
  const rows = Math.ceil((view.mid + view.height / 2 + 0.5) / rowTicks) - bottomRow;
  // Quantity plus one, zero for unknown. Stored column by column, the order the cells are read in: that is much faster.
  const largest = new Uint32Array(cols * rows);
  const above = asks === undefined ? null : new Uint8Array(cols * rows); // 1: the largest one is an ask
  const lowest = bottomRow * groupY;
  const highest = lowest + rows * groupY;
  for (let c = firstFrom(store.columns, left); c < store.columns.length; c += 1) {
    const { t, first, cells, bid } = store.columns[c];
    if (t >= view.right) break;
    const start = Math.floor((t - left) / colMs) * rows;
    const from = Math.max(lowest, first);
    const to = Math.min(highest, first + cells.length);
    let at = start + Math.floor((from - lowest) / groupY);
    let room = groupY - ((from - lowest) % groupY);
    const firstAsk = Math.floor(bid / store.row) + 1 - first; // the row that holds the best bid counts as bids
    for (let i = from - first; i < to - first; i += 1) {
      const qty = cells[i] < MAX_QTY ? cells[i] + 1 : MAX_QTY;
      if (qty > largest[at]) {
        largest[at] = qty;
        if (above !== null) above[at] = i >= firstAsk ? 1 : 0;
      }
      if ((room -= 1) === 0) { at += 1; room = groupY; }
    }
  }
  const pixels = new Uint32Array(cols * rows);
  for (let x = 0; x < cols; x += 1) {
    for (let y = 0, at = x * rows + rows - 1, to = x; y < rows; y += 1, at -= 1, to += cols) if (largest[at] > 0) pixels[to] = (asks !== undefined && above?.[at] === 1 ? asks : table)[classOf(largest[at] - 1)];
  }
  return { pixels, cols, rows, left, colMs, top: (bottomRow + rows) * rowTicks - 0.5, rowTicks };
}

/** A trade mark on screen: what was traded in `seconds` from `t` in one price row. */
export interface Mark { t: number; row: number; buy: number; sell: number }

/** Trades added up by `seconds` and price row, within these times and rows. */
function group(store: HeatStore, seconds: number, from: number, to: number, low: number, high: number): Mark[] {
  const length = seconds * 1000;
  const found = new Map<string, Mark>();
  for (const [second, bubbles] of store.bubbles) {
    if (second < from || second > to) continue;
    const t = Math.floor(second / length) * length;
    for (const { row, buy, sell } of bubbles) {
      if (row < low || row > high) continue;
      const key = `${t}/${row}`;
      const mark = found.get(key);
      if (mark === undefined) found.set(key, { t, row, buy, sell });
      else { mark.buy += buy; mark.sell += sell; }
    }
  }
  return [...found.values()];
}

/** The marks in view. Zoomed out, seconds closer than `apart` pixels share one, so their number stays small. */
export function marksIn(store: HeatStore, view: HeatView, width: number, apart = 5): { marks: Mark[]; seconds: number } {
  const seconds = Math.max(1, Math.ceil((apart * view.span) / width));
  const length = seconds * 1000;
  const left = Math.floor((view.right - view.span * 1000) / length) * length; // whole marks only: none shrinks as it leaves
  const right = Math.ceil(view.right / length) * length;
  return { marks: group(store, seconds, left, right, (view.mid - view.height / 2) / store.row - 1, (view.mid + view.height / 2) / store.row + 1), seconds };
}

/** What 99 in 100 of all loaded marks of `seconds` do not exceed. */
export function largestMark(store: HeatStore, seconds: number): number {
  const sizes = group(store, seconds, -Infinity, Infinity, -Infinity, Infinity).map((m) => m.buy + m.sell).sort((a, b) => a - b);
  return sizes[Math.ceil(sizes.length * 0.99) - 1] ?? 1;
}

// --- reading --------------------------------------------------------------------------------------

export interface CellReading {
  t: number;
  /** First and last tick of the row. */
  from: number;
  to: number;
  /** Null: unknown. */
  qty: number | null;
  side: "bid" | "ask" | "both" | null;
  buy: number;
  sell: number;
  /** The feed had been quiet for long: the quantity may be old. */
  stale: boolean;
}

const sideOf = (from: number, to: number, column: HeatColumn) => (to <= column.bid ? "bid" : from >= column.ask ? "ask" : "both");

export function readCell(store: HeatStore, view: HeatView, x: number, y: number, width: number, height: number): CellReading {
  const t = Math.floor(timeAt(view, x, width) / 1000) * 1000;
  const row = Math.floor((tickAt(view, y, height) + 0.5) / store.row);
  const column = store.columnAt(t);
  const qty = column?.cells[row - column.first] ?? null;
  const from = row * store.row;
  const to = from + store.row - 1;
  const bubble = store.bubbles.get(t)?.find((b) => b.row === row);
  return { t, from, to, qty, side: column === null || qty === null ? null : sideOf(from, to, column), buy: bubble?.buy ?? 0, sell: bubble?.sell ?? 0, stale: column?.stale === true };
}

export interface RestingRow { from: number; to: number; qty: number; side: "bid" | "ask" | "both"; distance: number }

/** The rows that hold the most in one column, largest first, with their distance in ticks from the middle price. */
export function largestRows(column: HeatColumn, row: number, count: number): RestingRow[] {
  const mid = (column.bid + column.ask) / 2;
  return Array.from(column.cells, (qty, i) => ({ qty, i })).filter((r) => r.qty > 0).sort((a, b) => b.qty - a.qty).slice(0, count).map(({ qty, i }) => {
    const from = (column.first + i) * row;
    const to = from + row - 1;
    return { from, to, qty, side: sideOf(from, to, column), distance: (from + to) / 2 - mid };
  });
}

/** Round steps for an axis: 1, 2 or 5 times a power of ten, at least `least`. */
export function niceStep(least: number): number {
  const power = 10 ** Math.floor(Math.log10(least));
  return [1, 2, 5, 10].map((m) => m * power).find((s) => s >= least * 0.999) ?? 10 * power;
}

const TIME_STEPS = [5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600];
export const niceSeconds = (least: number) => TIME_STEPS.find((s) => s >= least) ?? 3600;
