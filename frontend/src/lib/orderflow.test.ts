import { describe, expect, it } from "vitest";
import type { FlowBar } from "../api/market";
import { bidShare, deltaPlot, depthRows, istClock, istDay, qtyText, signedQty } from "./orderflow";

const bar = (delta: number, cum: number): FlowBar => ({
  time: "2026-12-28T03:45:00+00:00", open: "1", high: "1", low: "1", close: "1", buy: 0, sell: 0, volume: 0, delta, cum_delta: cum, levels: [], poc: null,
});

describe("order flow helpers", () => {
  it("writes quantities in short Indian form", () => {
    expect(qtyText(950)).toBe("950");
    expect(qtyText("12500")).toBe("12.5K");
    expect(qtyText(340000)).toBe("3.40L");
    expect(qtyText(12500000)).toBe("1.25Cr");
    expect(qtyText(null)).toBe("–");
    expect(signedQty(1200)).toBe("+1,200");
    expect(signedQty(-850)).toBe("−850");
    expect(signedQty(0)).toBe("0");
  });

  it("pairs bids and asks and sizes each bar against the largest quantity", () => {
    const rows = depthRows({
      bids: [{ price: "100.00", qty: "200", orders: "3" }, { price: "99.95", qty: "50", orders: null }],
      asks: [{ price: "100.10", qty: "100", orders: null }],
    });
    expect(rows).toHaveLength(2);
    expect(rows[0].bidShare).toBe(1);
    expect(rows[0].askShare).toBe(0.5);
    expect(rows[1].ask).toBeNull();
    expect(rows[1].bidShare).toBe(0.25);
    expect(depthRows({ bids: [], asks: [] })).toEqual([]);
  });

  it("gives the bid side's share of resting quantity", () => {
    expect(bidShare("900", "300")).toBe(0.75);
    expect(bidShare(null, null)).toBeNull();
  });

  it("plots delta bars around zero and the running total below", () => {
    const plot = deltaPlot([bar(100, 100), bar(-50, 50)], 200, 100);
    expect(plot.columns).toHaveLength(2);
    expect(plot.columns[0].up).toBe(true);
    expect(plot.columns[0].y).toBeLessThan(plot.zeroY);
    expect(plot.columns[1].y).toBe(plot.zeroY);
    expect(plot.columns[0].height).toBeGreaterThan(plot.columns[1].height);
    expect(plot.line.split(" ")).toHaveLength(2);
    expect(deltaPlot([], 200, 100).columns).toEqual([]);
  });

  it("shows the time in IST", () => {
    expect(istClock("2026-12-28T03:45:00+00:00")).toBe("09:15");
    expect(istClock("2026-12-28T03:45:07+00:00", true)).toBe("09:15:07");
    expect(istDay("2026-12-24T20:52:51+00:00")).toBe("Fri 25 Dec"); // 02:22 IST the next day
  });
});
