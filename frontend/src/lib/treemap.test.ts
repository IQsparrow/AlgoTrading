import { describe, expect, it } from "vitest";
import { heatClass, signedPct, turnoverText } from "./heatmap";
import { treemap } from "./treemap";

describe("treemap", () => {
  const items = [{ id: "a", v: 6 }, { id: "b", v: 6 }, { id: "c", v: 4 }, { id: "d", v: 3 }, { id: "e", v: 2 }, { id: "f", v: 2 }, { id: "g", v: 1 }];

  it("fills the box with areas in proportion to the weights, without overlap", () => {
    const placed = treemap(items, (i) => i.v, 600, 400);
    expect(placed).toHaveLength(7);
    const total = items.reduce((a, i) => a + i.v, 0);
    for (const p of placed) {
      expect(p.w * p.h).toBeCloseTo((p.item.v / total) * 600 * 400, 6);
      expect(p.x).toBeGreaterThanOrEqual(-1e-9);
      expect(p.y).toBeGreaterThanOrEqual(-1e-9);
      expect(p.x + p.w).toBeLessThanOrEqual(600 + 1e-6);
      expect(p.y + p.h).toBeLessThanOrEqual(400 + 1e-6);
    }
    for (let i = 0; i < placed.length; i += 1) {
      for (let j = i + 1; j < placed.length; j += 1) {
        const a = placed[i];
        const b = placed[j];
        const overlapW = Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x);
        const overlapH = Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y);
        expect(overlapW > 1e-6 && overlapH > 1e-6).toBe(false);
      }
    }
  });

  it("puts the largest first, keeps tiles near square, and drops items without weight", () => {
    const placed = treemap([...items, { id: "zero", v: 0 }, { id: "bad", v: Number.NaN }], (i) => i.v, 600, 400);
    expect(placed.map((p) => p.item.id)).toEqual(["a", "b", "c", "d", "e", "f", "g"]);
    expect(placed[0].x).toBe(0);
    expect(placed[0].y).toBe(0);
    for (const p of placed) expect(Math.max(p.w / p.h, p.h / p.w)).toBeLessThan(3);
  });

  it("gives a tiny item a minimum share, and nothing for an empty box", () => {
    const placed = treemap([{ id: "big", v: 1000 }, { id: "tiny", v: 0.001 }], (i) => i.v, 100, 100, 0.01);
    const tiny = placed.find((p) => p.item.id === "tiny");
    expect((tiny?.w ?? 0) * (tiny?.h ?? 0)).toBeGreaterThan(90);
    expect(treemap(items, (i) => i.v, 0, 400)).toEqual([]);
    expect(treemap([], () => 1, 600, 400)).toEqual([]);
  });
});

describe("heatmap colours and text", () => {
  it("steps at 0.5, 1, 2 and 3 percent either way", () => {
    expect(["0.00", "0.49", "-0.49", "0.50", "1.00", "2.00", "3.00", "12.5", "-0.50", "-1.2", "-2.9", "-3.00", "x"].map(heatClass)).toEqual([
      "heat-flat", "heat-flat", "heat-flat", "heat-up-1", "heat-up-2", "heat-up-3", "heat-up-4", "heat-up-4",
      "heat-down-1", "heat-down-2", "heat-down-3", "heat-down-4", "heat-flat",
    ]);
  });

  it("writes the sign and Indian turnover units", () => {
    expect(["4.00", "-2.5", "0"].map(signedPct)).toEqual(["+4.00%", "−2.50%", "0.00%"]);
    expect(["12345678901.50", "5670000", "950"].map(turnoverText)).toEqual(["₹1,235 Cr", "₹56.7 L", "₹950"]);
  });
});
