import { describe, expect, it } from "vitest";
import {
  classOf, classStart, colourTable, follow, HeatStore, largestMark, largestRows, marksIn, niceSeconds, niceStep, openingSpan, raster, readCell, scaleOf, strength, tickAt, timeAt, xOf, yOf, zoom,
  type HeatColumn, type HeatView, type Limits, type Rgb,
} from "./flowHeatmap";

const column = (second: number, first: number, cells: number[], bid = 100, ask = 101): HeatColumn => ({ t: second * 1000, first, cells: Uint32Array.from(cells), bid, ask });
const store = (row: number, ...columns: HeatColumn[]) => { const s = new HeatStore(row, 1); s.add(columns, []); return s; };
const view: HeatView = { right: 10_000, span: 10, mid: 100, height: 20 };
const limits: Limits = { minSpan: 5, maxSpan: 60, minHeight: 10, maxHeight: 100 };

describe("the store", () => {
  it("keeps the chosen minutes, in order and once", () => {
    const s = new HeatStore(1, 1);
    s.add([column(1, 0, [1]), column(2, 0, [2]), column(2, 0, [9])], [[1, 1500, 100, 5, 1]]);
    expect(s.columns.map((c) => c.t)).toEqual([1000, 2000]);
    expect(s.columnAt(2999)?.cells[0]).toBe(2);
    expect(s.columnAt(3000)).toBeNull();
    s.add([column(62, 0, [3])], []);
    expect(s.columns.map((c) => c.t)).toEqual([62_000]);
    expect(s.bubbles.size).toBe(0);
  });

  it("adds up trades by second, price row and side", () => {
    const s = new HeatStore(5, 1);
    s.add([], [[1, 7001, 102, 3, 1], [2, 7999, 104, 4, 1], [3, 7999, 100, 2, -1], [4, 8000, 100, 9, -1], [5, 7500, 105, 1, 1]]);
    expect(s.bubbles.get(7000)).toEqual([{ row: 20, buy: 7, sell: 2 }, { row: 21, buy: 1, sell: 0 }]);
    expect(s.bubbles.get(8000)).toEqual([{ row: 20, buy: 0, sell: 9 }]);
  });
});

describe("the view", () => {
  it("turns times and prices into places and back", () => {
    expect([xOf(view, 0, 500), xOf(view, 10_000, 500)]).toEqual([0, 500]);
    expect([yOf(view, 110, 200), yOf(view, 100, 200), yOf(view, 90, 200)]).toEqual([0, 100, 200]);
    expect(timeAt(view, 250, 500)).toBe(5000);
    expect(tickAt(view, 50, 200)).toBe(105);
  });

  it("zooms around the pointer and stops at its limits", () => {
    const closer = zoom(view, 0.5, 0.5, 0.25, 0.75, limits);
    expect(closer).toMatchObject({ span: 5, height: 10 });
    expect(timeAt(closer, 25, 100)).toBeCloseTo(timeAt(view, 25, 100));
    expect(tickAt(closer, 75, 100)).toBeCloseTo(tickAt(view, 75, 100));
    expect(zoom(view, 100, 100, 1, 0.5, limits)).toMatchObject({ span: 60, height: 100, right: 10_000, mid: 100 });
  });

  it("opens on what is loaded, from one to five minutes", () => {
    expect(openingSpan(new HeatStore(1, 1))).toBe(300);
    expect(openingSpan(store(1, column(1, 0, [1])))).toBe(60);
    const s = new HeatStore(1, 60);
    s.add([column(1, 0, [1]), column(200, 0, [1])], []);
    expect(openingSpan(s)).toBe(210);
    s.add([column(2000, 0, [1])], []);
    expect(openingSpan(s)).toBe(300);
  });

  it("follows the newest second, and the price only when it nears the edge", () => {
    const s = store(1, column(20, 90, [1], 103, 104));
    expect(follow(view, s, true, true)).toEqual({ ...view, right: 21_300 });
    s.add([column(21, 90, [1], 106, 107)], []);
    expect(follow(view, s, false, true)).toEqual({ ...view, mid: 106.5 });
    expect(follow(view, s, false, false)).toEqual(view);
  });
});

describe("the colour scale", () => {
  it("sorts quantities into classes about 3% wide", () => {
    for (const qty of [1, 2, 3, 31, 32, 33, 1000, 850_143, 2 ** 31, 2 ** 32 - 1]) {
      const start = classStart(classOf(qty));
      expect(start).toBeLessThanOrEqual(qty);
      expect(qty / start).toBeLessThan(1.033);
    }
    expect(classOf(2 ** 32 - 1)).toBe(1023);
  });

  it("is set by a percentile, so one huge order does not flatten the rest", () => {
    const s = store(1, column(1, 0, [0, ...Array.from({ length: 99 }, () => 64), 1_000_000]));
    expect(scaleOf(s, "p99")).toEqual({ kind: "p99", low: 0, high: 64 });
    expect(scaleOf(s, "log").high).toBeGreaterThan(900_000);
    expect(scaleOf(new HeatStore(1, 1), "p99").high).toBe(1);
  });

  it("goes from nothing to the top", () => {
    const linear = { kind: "p99", low: 0, high: 100 } as const;
    expect([0, 50, 100, 5000].map((q) => strength(q, linear))).toEqual([0, 0.5, 1, 1]);
    const log = { kind: "log", low: 10, high: 1000 } as const;
    expect([0, 5, 10, 100, 1000].map((q) => Number(strength(q, log).toFixed(3)))).toEqual([0, 0, 0, 0.5, 1]);
    const stops: Rgb[] = [[0, 0, 0], [100, 0, 0], [255, 255, 255]];
    const table = colourTable({ kind: "p99", low: 0, high: 64 }, stops);
    expect(table[classOf(0)]).toBe(0xff000000);
    expect(table[classOf(32)]).toBe(0xff000064);
    expect(table[classOf(9999)]).toBe(0xffffffff);
  });
});

describe("the picture", () => {
  const table = new Uint32Array(1024).map((_, i) => i + 1);

  it("has one pixel a cell and leaves unknown ones clear", () => {
    const s = store(1, column(8, 99, [2, 0, 4]), column(9, 100, [8]));
    const found = raster(s, { right: 10_000, span: 3, mid: 100, height: 4 }, 300, 400, table);
    expect([found.cols, found.rows, found.left, found.top]).toEqual([3, 5, 7000, 102.5]);
    const lines = Array.from({ length: found.rows }, (_, y) => [...found.pixels.slice(y * found.cols, (y + 1) * found.cols)]);
    const c = (qty: number) => classOf(qty) + 1;
    expect(lines).toEqual([
      [0, 0, 0], // 102
      [0, c(4), 0], // 101
      [0, c(0), c(8)], // 100: known to be empty, then 8
      [0, c(2), 0], // 99
      [0, 0, 0], // 98
    ]);
  });

  it("shows the largest cell when several share a pixel", () => {
    const s = store(1, ...Array.from({ length: 10 }, (_, i) => column(i, 96, [1, 1, 1, i === 3 ? 500 : 1, 1, 1, 1, 1])));
    const found = raster(s, { right: 10_000, span: 10, mid: 100, height: 8 }, 2, 2, table);
    expect([found.cols, found.colMs, found.rowTicks]).toEqual([2, 5000, 4]);
    expect([...found.pixels]).toContain(classOf(500) + 1);
  });

  it("keeps the largest possible quantity", () => {
    const s = store(1, column(9, 100, [2 ** 32 - 1]));
    expect([...raster(s, { right: 10_000, span: 1, mid: 100, height: 2 }, 100, 100, table).pixels]).toContain(1024);
  });

  it("gives close seconds one trade mark when zoomed out, with nothing lost", () => {
    const s = new HeatStore(1, 60);
    s.add([], Array.from({ length: 100 }, (_, i) => [i, i * 1000, 100, 2, i % 2 === 0 ? 1 : -1]));
    const near = marksIn(s, { right: 100_000, span: 100, mid: 100, height: 10 }, 1000);
    expect([near.seconds, near.marks.length]).toEqual([1, 100]);
    const far = marksIn(s, { right: 100_000, span: 100, mid: 100, height: 10 }, 50);
    expect([far.seconds, far.marks.length]).toEqual([10, 10]);
    expect(far.marks[0]).toEqual({ t: 0, row: 100, buy: 10, sell: 10 });
    expect([largestMark(s, 1), largestMark(s, 10), largestMark(new HeatStore(1, 1), 1)]).toEqual([2, 20, 1]);
    expect(marksIn(s, { right: 100_000, span: 100, mid: 500, height: 10 }, 50).marks).toEqual([]);
  });

  it("draws nothing without data", () => {
    expect(raster(new HeatStore(1, 1), view, 100, 100, table).pixels.every((p) => p === 0)).toBe(true);
  });
});

describe("reading", () => {
  it("tells unknown from empty, and which side it is", () => {
    const s = store(1, column(9, 99, [2, 0, 4]));
    s.add([], [[1, 9100, 100, 6, -1]]);
    const at = (tick: number, t = 9500) => readCell(s, view, xOf(view, t, 100), yOf(view, tick, 100), 100, 100);
    expect(at(99)).toMatchObject({ from: 99, to: 99, qty: 2, side: "bid", buy: 0, sell: 0 });
    expect(at(100)).toMatchObject({ qty: 0, side: "bid", sell: 6 });
    expect(at(101)).toMatchObject({ qty: 4, side: "ask" });
    expect(at(98)).toMatchObject({ qty: null, side: null });
    expect(at(99, 3000)).toMatchObject({ t: 3000, qty: null });
  });

  it("lists the largest rows with their distance", () => {
    const found = largestRows(column(1, 9, [5, 0, 40, 30], 104, 105), 10, 3);
    expect(found.map((r) => [r.from, r.to, r.qty, r.side, r.distance])).toEqual([[110, 119, 40, "ask", 10], [120, 129, 30, "ask", 20], [90, 99, 5, "bid", -10]]);
    expect(largestRows(column(1, 10, [5], 104, 105), 10, 3)[0].side).toBe("both");
  });

  it("chooses round axis steps", () => {
    expect([0.3, 1, 3, 7, 12].map(niceStep)).toEqual([0.5, 1, 5, 10, 20]);
    expect([1, 12, 100, 9999].map(niceSeconds)).toEqual([5, 15, 120, 3600]);
  });
});

describe("the options of a feed with few levels", () => {
  const stops: Rgb[] = [[0, 0, 0], [255, 255, 255]];

  it("gives the rows from the best ask up their own colours", () => {
    const s = store(1, column(9, 99, [5, 5, 5, 5], 100, 101));
    const [bids, asks] = [1, 2].map((colour) => colourTable({ kind: "p99", low: 0, high: 5 }, stops).fill(colour));
    const seen = (found: { pixels: Uint32Array }, colour: number) => found.pixels.filter((p) => p === colour).length;
    const both = raster(s, { right: 10_000, span: 1, mid: 100.5, height: 4 }, 40, 40, bids, asks);
    expect(seen(both, 1)).toBeGreaterThan(0);
    expect(seen(both, 1)).toBe(seen(both, 2));
    expect(seen(raster(s, { right: 10_000, span: 1, mid: 100.5, height: 4 }, 40, 40, bids), 2)).toBe(0);
  });

  it("draws quantities below the smallest one asked for as nothing", () => {
    const table = colourTable({ kind: "p99", low: 0, high: 1300 }, stops, 650);
    expect(table[classOf(600)]).toBe(table[0]);
    expect(table[classOf(650)]).not.toBe(table[0]);
    expect(table[classOf(1300)]).not.toBe(table[0]);
  });
});
