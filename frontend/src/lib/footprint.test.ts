// @vitest-environment jsdom
import { describe, expect, it } from "vitest";
import { cellAt, fittingRow, followBars, FootStore, footLimits, MARK, openingView, shortQty, signedQty, stacks, standsOut, type FootBar } from "./footprint";
import { drawFootprint, FOOT_AXIS, type FootKind } from "./footprintDraw";
import { readColours } from "./flowHeatmapDraw";

const MIN = 60_000;
const bar = (n: number, more: Partial<FootBar> = {}): FootBar => ({
  t: n * MIN, open: 1000, high: 1019, low: 1000, close: 1010, buy: 9, sell: 3, trades: 4, poc: 101, complete: true, forming: false,
  rows: [[100, 2, 3, 0], [101, 7, 0, MARK.diagonalBuy]], ...more,
});
const filled = (...bars: FootBar[]) => { const s = new FootStore(10, MIN, 60); s.add(bars); return s; };

describe("footprint bars", () => {
  it("replaces a bar that comes again and keeps the newest", () => {
    const s = new FootStore(10, MIN, 2);
    s.add([bar(1), bar(2)]);
    s.add([bar(2, { buy: 50 }), bar(3)]);
    expect(s.bars.map((b) => [b.t / MIN, b.buy])).toEqual([[2, 50], [3, 9]]);
    s.clear();
    expect([s.last, s.price]).toEqual([null, null]);
  });

  it("takes the price of now from the last bar with a trade", () => {
    expect(filled(bar(1, { close: 1005 }), bar(2, { open: null, high: null, low: null, close: null, rows: [], poc: null })).price).toBe(1005);
  });

  it("tells which side stands out", () => {
    const marks = MARK.diagonalBuy | MARK.stackedBuy | MARK.sameSell;
    expect(standsOut(marks, "diagonal")).toEqual({ buy: true, sell: false, stackedBuy: true, stackedSell: false });
    expect(standsOut(marks, "same")).toEqual({ buy: false, sell: true, stackedBuy: false, stackedSell: false });
    expect(Object.values(standsOut(marks, "off")).some(Boolean)).toBe(false);
  });

  it("groups stacked rows", () => {
    const up = MARK.diagonalBuy | MARK.stackedBuy;
    const rows = [100, 101, 102, 105, 106, 107].map((r): [number, number, number, number] => [r, 9, 1, up]);
    expect(stacks(bar(1, { rows }))).toEqual([{ side: "buy", from: 100, to: 102 }, { side: "buy", from: 105, to: 107 }]);
    expect(stacks(bar(1))).toEqual([]);
  });

  it("writes quantities in a few characters, never a small one as zero", () => {
    expect([0, 1, 45, 7_250, 38_120, 99_960, 412_000, 999_600, 1_290_000, 250_000_000].map((q) => shortQty(q, 0.001))).toEqual(["0", "0.001", "0.045", "7.25", "38.1", "100", "412", "1.0k", "1.3k", "250k"]);
    expect([signedQty(1500, 0.001), signedQty(-1500, 0.001), signedQty(0, 0.001)]).toEqual(["+1.50", "−1.50", "0"]);
  });
});

describe("footprint view", () => {
  it("opens with columns wide enough to read and the newest bar at the right", () => {
    const s = filled(...Array.from({ length: 30 }, (_, i) => bar(i)));
    const wide = openingView(s, 1300, 500);
    expect(wide.span).toBe(12 * 60);
    expect(wide.right).toBe(30 * MIN + 12 * 60 * 15);
    expect(openingView(s, 250, 500).span).toBe(2 * 60);
    expect(wide.mid).toBe((1000 + 1019) / 2);
    expect(500 / (wide.height / 10)).toBe(24); // few prices: rows no taller than 24 pixels
  });

  it("shows the price when the whole range would be too small to read", () => {
    const s = filled(bar(1, { low: 1000, high: 9000, close: 8000 }));
    const view = openingView(s, 600, 420);
    expect([view.mid, 420 / (view.height / 10)]).toEqual([8000, 14]);
  });

  it("follows the newest bar, and the price only when it nears an edge", () => {
    const s = filled(bar(1), bar(2, { close: 1030 }));
    const view = { right: 0, span: 60, mid: 1000, height: 100 };
    expect(followBars(view, s, true, true)).toMatchObject({ right: 3 * MIN + 900, mid: 1000 });
    s.add([bar(3, { close: 1050 })]);
    expect(followBars(view, s, false, true)).toMatchObject({ right: 0, mid: 1050 });
    expect(followBars(view, new FootStore(1, MIN, 5), true, true)).toBe(view);
  });

  it("finds the cell under the pointer", () => {
    const s = filled(bar(0), bar(1));
    const view = { right: 2 * MIN, span: 120, mid: 1009.5, height: 40 }; // rows 99 to 102, 100 pixels each
    expect(cellAt(s, view, 150, 150, 200, 400)).toMatchObject({ bar: { t: MIN }, row: 101, cell: [101, 7, 0, 1] });
    expect(cellAt(s, view, 50, 50, 200, 400)).toMatchObject({ bar: { t: 0 }, row: 102, cell: null });
    expect(cellAt(s, { ...view, right: 9 * MIN }, 50, 50, 200, 400)).toBeNull();
  });

  it("takes a larger price row when the last bars would not fit", () => {
    const sizes = [1, 10, 20, 50];
    expect(fittingRow(filled(bar(1)), sizes, 10)).toBe(10); // never smaller than the usual one
    expect(fittingRow(filled(bar(1), bar(2, { high: 1600 })), sizes, 10)).toBe(20);
    expect(fittingRow(filled(bar(1, { high: 90_000 })), sizes, 10)).toBe(50);
    expect(fittingRow(filled(bar(1, { high: 90_000 }), ...Array.from({ length: 8 }, (_, i) => bar(i + 2))), sizes, 10)).toBe(10); // long ago
    expect(fittingRow(new FootStore(10, MIN, 5), sizes, 10)).toBe(10);
  });

  it("limits the zoom from one bar to all of them", () => {
    expect(footLimits(10, MIN, 60)).toEqual({ minSpan: 60, maxSpan: 4320, minHeight: 60, maxHeight: 4000 });
  });
});

function texts(kind: FootKind, span: number, store = filled(bar(1), bar(2))): string[] {
  const written: string[] = [];
  const ctx = new Proxy({}, { get: (_t, name) => (name === "fillText" ? (text: string) => written.push(text) : () => null), set: () => true }) as CanvasRenderingContext2D;
  drawFootprint(ctx, {
    store, view: { right: 3 * MIN, span, mid: 1010, height: 100 }, width: 400 + FOOT_AXIS.right, height: 200 + FOOT_AXIS.bottom, colours: readColours(), kind, imbalance: "diagonal", step: 1, pointer: null, picked: null, priceText: String,
  });
  return written;
}

describe("footprint picture", () => {
  it("writes sold on the left of bought, or volume, or delta", () => {
    expect(texts("bidask", 120).slice(0, 6)).toEqual(["3.00", "2.00", "×", "0", "7.00", "×"]);
    expect(texts("volume", 120).slice(0, 2)).toEqual(["5.00", "7.00"]);
    expect(texts("delta", 120).slice(0, 2)).toEqual(["−1.00", "+7.00"]);
  });

  it("points to a bar outside the prices shown", () => {
    const far = (price: number) => bar(2, { open: price, high: price, low: price, close: price, rows: [[price / 10, 1, 0, 0]] });
    expect(texts("bidask", 120, filled(bar(1), far(5000)))).toContain("▲");
    expect(texts("bidask", 120, filled(bar(1), far(500)))).toContain("▼");
    expect(texts("bidask", 120).some((t) => "▲▼".includes(t))).toBe(false);
  });

  it("leaves numbers out when they could not be read, and everything before the first trade", () => {
    expect(texts("bidask", 1200)).not.toContain("×");
    expect(texts("bidask", 120, new FootStore(10, MIN, 5))).toEqual([]);
  });
});
