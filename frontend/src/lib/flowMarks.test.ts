import { describe, expect, it } from "vitest";
import type { FlowGap, FlowStructure, FlowWall } from "../api/orderflowWalls";
import { flowMarks, lasting, nearestWall, structureRows } from "./flowMarks";

const T = (minute: number) => `2026-12-25T10:${String(minute).padStart(2, "0")}:00.000+00:00`;
const ms = (minute: number) => Date.parse(T(minute));
const all = { walls: true, gaps: true, structure: true, candidates: true };

const wall = (more: Partial<FlowWall> = {}): FlowWall => ({
  number: 1, side: "BID", price: "3644.00", qty: "200.000", start: "200.000", peak: "200.000", since: T(1), since_known: true, seconds: 60, ended: null, end: null,
  traded: "0.000", withdrawn: "0.000", unexplained: "0.000", added: "0.000", replenished: "0.000",
  score: 60, score_size: 30, score_time: 10, score_distance: 20, distance: "2.00", moved_from: null, moved_to: null, ...more,
});
const gap = (more: Partial<FlowGap> = {}): FlowGap => ({
  way: "UP", low: "3645.00", high: "3646.00", at: T(2), known: T(4), state: "OPEN", left_low: "3645.00", left_high: "3646.00", touched: null, filled: null, certain: true, ...more,
});
const swing = (minute: number, price: string) => ({ kind: "HIGH" as const, price, at: T(minute), known: T(minute + 3), complete: true });
const structure: FlowStructure = {
  interval: "1m", bars: [], gaps: [gap(), gap({ at: T(5), known: T(7), state: "PARTLY", left_high: "3645.40", certain: false }), gap({ way: "DOWN", at: T(6), known: T(8), state: "FILLED", filled: T(9) })],
  swings: [swing(3, "3647.00")],
  breaks: [{ kind: "CHOCH", way: "DOWN", price: "3644.50", swing_at: T(3), at: T(9), known: T(10), complete: false }],
  divergences: [{ way: "DOWN", first: swing(3, "3647.00"), second: swing(8, "3647.50"), known: T(11), complete: true }],
  absorptions: [{ side: "SELL", low: "3645.10", high: "3645.19", qty: "80.000", moved: "0.05", at: T(4), known: T(6) }],
};

describe("flowMarks", () => {
  it("draws an ended wall to its end and a standing one to the newest bar", () => {
    const { walls } = flowMarks([wall({ qty: "100.000" }), wall({ number: 2, side: "ASK", ended: T(5), end: "traded", qty: "0.000", peak: "400.000" })], null, all);
    expect(walls).toEqual([
      { side: "ASK", price: 3644, from: ms(1), to: ms(5), weight: 1, label: "0" },
      { side: "BID", price: 3644, from: ms(1), to: null, weight: 0.25, label: "100" },
    ]);
  });

  it("draws what is left of a gap, up to when it was filled", () => {
    const { gaps, breaks, pairs, absorbed, swings } = flowMarks([], structure, all);
    expect(gaps.map((g) => [g.low, g.high, g.to])).toEqual([[3645, 3646, null], [3645, 3645.4, null], [3645, 3646, ms(9)]]);
    expect(breaks).toEqual([{ price: 3644.5, from: ms(3), to: ms(9), label: "CHoCH" }]);
    expect(pairs).toEqual([{ from: ms(3), to: ms(8), first: 3647, second: 3647.5, high: true }]);
    expect(absorbed).toEqual([{ price: 3645.1, at: ms(4), bought: false }]);
    expect(swings).toEqual([{ price: 3647, at: ms(3), high: true }]);
  });

  it("leaves out what is switched off", () => {
    const none = flowMarks([wall()], structure, { walls: false, gaps: false, structure: false, candidates: false });
    expect(Object.values(none).every((list) => list.length === 0)).toBe(true);
  });
});

it("lists gaps, breaks and candidates by the time they were known", () => {
  expect(structureRows(structure).map((r) => [r.what, r.price, r.state])).toEqual([
    ["Divergence candidate", "3,647.00, then 3,647.50", "Higher price, CVD not higher"],
    ["CHoCH down", "3,644.50", "Closed below the last swing low, trades missing"],
    ["Price gap down", "3,645.00 to 3,646.00", "Filled"],
    ["Price gap up", "3,645.00 to 3,646.00", "Partly filled, 3,645.00 to 3,645.40 left, trades missing since"],
    ["Absorption candidate", "3,645.10 to 3,645.19", "80.000 sold, price went 0.05 further"],
    ["Price gap up", "3,645.00 to 3,646.00", "Open"],
  ]);
});

it("finds the nearest standing wall and writes durations", () => {
  const walls = [wall({ distance: "3.10" }), wall({ number: 2, distance: "0.90" }), wall({ number: 3, distance: null, ended: T(3) })];
  expect(nearestWall(walls, "BID")?.number).toBe(2);
  expect(nearestWall(walls, "ASK")).toBeNull();
  expect([5, 60, 3599, 11_100].map(lasting)).toEqual(["5 s", "1 min", "59 min", "3 h 05"]);
});
