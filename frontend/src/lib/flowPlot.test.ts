import { describe, expect, it } from "vitest";
import { barAt, flowPlot, type PlotBar } from "./flowPlot";

const bar = (close: string | null, delta: string, cvd: string, complete = true): PlotBar => ({ close, delta, cvd, complete });

describe("flowPlot", () => {
  it("draws each measure on its own scale", () => {
    const plot = flowPlot([bar("100", "4", "4"), bar("102", "-2", "2"), bar("101", "0", "2")], 400, 100);
    expect(plot.step).toBe(10); // 40 slots: three bars do not fill the plot
    expect([plot.price.low, plot.price.high]).toEqual([100, 102]);
    expect(plot.price.points).toBe("5.0,96.0 15.0,4.0 25.0,50.0");
    expect(plot.delta.peak).toBe(4);
    expect(plot.delta.columns).toHaveLength(2); // no bar for a delta of zero
    expect(plot.delta.columns[0]).toMatchObject({ index: 0, y: 4, height: 46, up: true });
    expect(plot.delta.columns[1]).toMatchObject({ index: 1, y: 50, height: 23, up: false });
    expect([plot.cvd.low, plot.cvd.high]).toEqual([0, 4]); // zero is always in view
    expect(plot.cvd.zeroY).toBe(96);
  });

  it("carries the price through quiet bars and leaves it out before the first trade", () => {
    expect(flowPlot([bar(null, "0", "0"), bar("100", "1", "1"), bar(null, "0", "1")], 400, 100).price.points).toBe("15.0,50.0 25.0,50.0");
  });

  it("draws a single bar as a short line", () => {
    expect(flowPlot([bar("100", "1", "1")], 400, 100).price.points).toBe("0.0,50.0 10.0,50.0");
  });

  it("joins neighbouring partial bars", () => {
    const plot = flowPlot([bar("1", "1", "1", false), bar("1", "1", "2", false), bar("1", "1", "3"), bar("1", "1", "4", false)], 400, 100);
    expect(plot.partial).toEqual([{ x: 0, width: 20 }, { x: 30, width: 10 }]);
  });

  it("copes with no bars", () => {
    const plot = flowPlot([], 400, 100);
    expect(plot.price.points + plot.cvd.points).toBe("");
    expect(plot.delta.columns).toEqual([]);
  });

  it("finds the bar under the pointer", () => {
    expect(barAt(0, 100)).toBe(0);
    expect(barAt(0.505, 100)).toBe(50);
    expect(barAt(1, 100)).toBeNull();
    expect(barAt(0.5, 3)).toBeNull();
  });
});
