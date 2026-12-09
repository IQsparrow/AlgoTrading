import { describe, expect, it } from "vitest";
import type { ForexHome, HomeAutomation, IndiaHome } from "../api/home";
import { curveChange, curveShape, homeSentence } from "./home";

const auto = (status: string): HomeAutomation => ({ id: status + Math.random(), name: "x", symbol: "s", where: "w", mode: "paper", status, has_position: null });
const india = (over: Partial<IndiaHome> = {}): IndiaHome => ({
  market: "india", as_of: "", currency: "INR", accounts: 1, approvals_waiting: 0,
  tiles: { equity: "100000.00", closed_today: "0.00", open_positions: 0, running: 0 },
  curve: { basis: "closed_trades", points: [] }, automation: [], ...over,
});
const forex = (over: Partial<ForexHome> = {}): ForexHome => ({
  market: "forex", as_of: "", currency: "USD", connection_id: "c1", connection_label: "Demo", connected: true, approvals_waiting: 0,
  tiles: { balance: null, equity: null, today: null, open_positions: 0, floating: null, running: 0 },
  curve: { basis: "deals", points: [] }, automation: [], ...over,
});

describe("homeSentence", () => {
  it("says what runs and what waits, in words", () => {
    expect(homeSentence(india({ accounts: 0 }))).toMatch(/^No paper account yet/);
    expect(homeSentence(india())).toBe("No deployments yet. Nothing is waiting for you.");
    expect(homeSentence(india({ automation: [auto("running"), auto("running"), auto("paused")] })))
      .toBe("2 deployments running, 1 paused. Nothing is waiting for you.");
    expect(homeSentence(forex({ automation: [auto("running"), auto("error")], approvals_waiting: 1 })))
      .toBe("1 bot running, 1 stopped by an error. 1 order waits for your approval.");
    expect(homeSentence(forex({ automation: [auto("stopped")], approvals_waiting: 2, connected: false })))
      .toBe("No bots running, 1 stopped. 2 orders wait for your approval. The bridge has not checked in yet.");
    expect(homeSentence(forex({ connection_id: null }))).toMatch(/^No MT5 connection yet/);
  });
});

describe("curve", () => {
  it("scales the points into the box, highest at the top, and keeps exact labels", () => {
    const shape = curveShape([{ day: "a", value: "100.00" }, { day: "b", value: "150.50" }, { day: "c", value: "125.00" }], 100, 50)!;
    expect(shape.line).toBe("M0.0,50.0 L50.0,0.0 L100.0,25.2");
    expect([shape.min, shape.max, shape.first, shape.last]).toEqual(["100.00", "150.50", "100.00", "125.00"]);
    expect(curveShape([{ day: "a", value: "1" }], 100, 50)).toBeNull();
  });

  it("works out the change exactly, without floating point", () => {
    expect(curveChange("100000.10", "100000.30")).toBe("0.20");
    expect(curveChange("1050.00", "1029.5")).toBe("-20.50");
    expect(curveChange("-5.00", "2.25")).toBe("7.25");
  });
});
