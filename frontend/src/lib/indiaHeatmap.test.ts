import { describe, expect, it } from "vitest";
import { HeatStore, type HeatColumn } from "./flowHeatmap";
import type { Colours } from "./flowHeatmapDraw";
import { candlesOf, indiaOverlay } from "./indiaHeatmap";

const M = 60_000;
const column = (t: number, last: number | null, stale = false): HeatColumn => ({ t, first: 90, cells: new Uint32Array(20), bid: 99, ask: 100, last, stale });
function store(...columns: HeatColumn[]) {
  const made = new HeatStore(1, 15);
  made.add(columns, []);
  return made;
}

describe("the Indian heatmap's overlay", () => {
  it("makes candles from the last price of each second, and none where no price was known", () => {
    const made = store(column(0, null), column(1000, 100), column(2000, 104), column(3000, 98), column(4000, 101), column(3 * M, 102));
    expect(candlesOf(made, 1)).toEqual([
      { t: 0, open: 100, high: 104, low: 98, close: 101 },
      { t: 3 * M, open: 102, high: 102, low: 102, close: 102 },
    ]);
    expect(candlesOf(made, 5)).toEqual([{ t: 0, open: 100, high: 104, low: 98, close: 102 }]);
    expect(candlesOf(store(column(0, null)), 1)).toEqual([]);
  });

  it("marks each quiet stretch once, and draws candles only when asked", () => {
    const rects: number[][] = [];
    const strokes: string[] = [];
    let colour = "";
    const ctx = new Proxy({}, {
      get: (_t, name) => (name === "fillRect" ? (...at: number[]) => rects.push(at.map(Math.round)) : name === "stroke" ? () => strokes.push(colour) : () => undefined),
      set: (_t, name, value) => { if (name === "strokeStyle") colour = String(value); return true; },
    }) as CanvasRenderingContext2D;
    const made = store(column(0, 100), column(1000, 100, true), column(2000, 99, true), column(3000, 99), column(5000, 98, true));
    const scene = { store: made, view: { right: 10_000, span: 10, mid: 100, height: 20 }, colours: { up: "up", down: "down", amber: "amber" } as Colours };
    indiaOverlay(0)(ctx, scene, 100, 50);
    expect(rects).toEqual([[10, 46, 20, 4], [50, 46, 10, 4]]);
    expect(strokes).toEqual([]);
    indiaOverlay(1)(ctx, scene, 100, 50);
    expect(strokes).toEqual(["down"]);
  });
});
