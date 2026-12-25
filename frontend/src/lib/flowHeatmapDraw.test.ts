// @vitest-environment jsdom
import { describe, expect, it, vi } from "vitest";
import { colourTable, HeatStore, scaleOf } from "./flowHeatmap";
import { HeatPainter, readColours, stopsOf } from "./flowHeatmapDraw";

/** A canvas context that only remembers the texts written on it. */
function context() {
  const texts: string[] = [];
  const circles: { colour: string; radius: number; turn: number }[] = [];
  let next = { radius: 0, turn: 0 };
  let colour = "";
  const ctx = new Proxy({}, {
    get: (_t, name) => (name === "fillText" ? (text: string) => texts.push(text) : name === "createImageData" ? (w: number, h: number) => ({ data: new Uint8ClampedArray(w * h * 4) }) : name === "measureText" ? () => ({ width: 10 })
      : name === "arc" ? (_x: number, _y: number, radius: number, from: number, to: number) => { next = { radius, turn: (to - from) / (2 * Math.PI) }; }
        : name === "beginPath" ? () => { next = { radius: 0, turn: 0 }; }
          : name === "fill" ? () => { if (next.radius > 0) circles.push({ colour, ...next }); } : () => null),
    set: (_t, name, value) => { if (name === "fillStyle") colour = String(value); return true; },
  }) as CanvasRenderingContext2D;
  return { ctx, texts, circles };
}

function draw(store: HeatStore) {
  const { ctx, texts, circles } = context();
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(ctx as never);
  vi.stubGlobal("ImageData", class { constructor(readonly data: Uint8ClampedArray) {} });
  const colours = readColours();
  new HeatPainter().draw(ctx, {
    store, view: { right: 61_000, span: 60, mid: 1000, height: 100 }, width: 600, height: 300, colours, table: colourTable(scaleOf(store, "p99"), stopsOf("amber", colours)),
    marks: "all", pointer: null, best: [1000, 1001], priceText: String,
  });
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  return { texts, circles, colours };
}

describe("the painter", () => {
  it("shows no prices and times before the first second", () => {
    expect(draw(new HeatStore(1, 1)).texts).toEqual([]);
  });

  it("writes prices and times once there is data", () => {
    const store = new HeatStore(1, 1);
    store.add([{ t: 60_000, first: 950, cells: new Uint32Array(100).fill(5), bid: 1000, ask: 1001 }], []);
    const { texts } = draw(store);
    expect(texts).toContain("1020");
    expect(texts).toContain("1001"); // the tag of the price of now
    expect(texts).not.toContain("1000"); // a label under the tag could not be read
    expect(texts.some((t) => /^\d\d:\d\d/.test(t))).toBe(true);
  });

  it("hides neither side of the trades: one circle, split by its shares, small ones on top", () => {
    const store = new HeatStore(1, 1);
    store.add([{ t: 60_000, first: 950, cells: new Uint32Array(100).fill(5), bid: 1000, ask: 1001 }], [[1, 60_100, 1000, 1, -1], [2, 60_200, 1001, 75, 1], [3, 60_300, 1001, 25, -1]]);
    const { circles, colours } = draw(store);
    expect(circles.map((c) => [c.colour, c.turn])).toEqual([[colours.up, 1], [colours.down, 0.25], [colours.down, 1]]);
    expect(circles[2].radius).toBeLessThan(circles[0].radius);
  });
});
