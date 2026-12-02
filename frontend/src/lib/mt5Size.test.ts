import { describe, expect, it } from "vitest";
import { brokerPositionSize, costOfPoints, sizeFormProblems, swapDescription } from "./mt5Size";

const gold = { point: "0.01", tick_size: "0.01", tick_value: "1", volume_min: "0.01", volume_max: "100", volume_step: "0.01" };

describe("broker position size", () => {
  it("sizes from the tick value and the stop in points, exactly", () => {
    expect(brokerPositionSize(gold, { equity: "10000", riskPercent: "1", stopPoints: "500" })).toEqual({
      lots: "0.20", lossAtStop: "100.00", lossPerLot: "500.00", tooSmall: false, cappedAtMax: false,
    });
  });

  it("shows lots with the step's decimals even when the broker pads its numbers with zeros", () => {
    const padded = { ...gold, volume_min: "0.01000000", volume_max: "100.00000000", volume_step: "0.01000000", tick_value: "1.00000000", tick_size: "0.01000000", point: "0.01000000" };
    expect(brokerPositionSize(padded, { equity: "10000", riskPercent: "1", stopPoints: "500" })?.lots).toBe("0.20");
  });

  it("rounds down to the volume step so the loss never exceeds the risk", () => {
    const result = brokerPositionSize({ ...gold, tick_value: "0.7" }, { equity: "10000", riskPercent: "1", stopPoints: "500" });
    expect(result?.lots).toBe("0.28");
    expect(result?.lossAtStop).toBe("98.00");
  });

  it("keeps decimals a float would lose", () => {
    const result = brokerPositionSize({ ...gold, volume_step: "0.001", volume_min: "0.001", tick_value: "0.3" }, { equity: "1000.10", riskPercent: "0.3", stopPoints: "7" });
    // 1000.10 * 0.3% = 3.0003; one lot at 7 points loses 2.1; 3.0003 / 2.1 = 1.42871... rounds down to 1.428
    expect(result?.lots).toBe("1.428");
    expect(result?.lossAtStop).toBe("3.00");
  });

  it("flags a size below the broker minimum and returns zero lots", () => {
    const result = brokerPositionSize(gold, { equity: "100", riskPercent: "1", stopPoints: "500" });
    expect(result).toMatchObject({ lots: "0.00", tooSmall: true });
  });

  it("limits the size to the broker maximum", () => {
    const result = brokerPositionSize(gold, { equity: "1000000000", riskPercent: "100", stopPoints: "1" });
    expect(result).toMatchObject({ lots: "100.00", cappedAtMax: true, tooSmall: false });
  });

  it("returns null when a symbol setting is not a usable number", () => {
    expect(brokerPositionSize({ ...gold, tick_size: "0" }, { equity: "1", riskPercent: "1", stopPoints: "1" })).toBeNull();
    expect(brokerPositionSize({ ...gold, tick_value: "n/a" }, { equity: "1", riskPercent: "1", stopPoints: "1" })).toBeNull();
  });

  it("names what is wrong with the form", () => {
    expect(Object.keys(sizeFormProblems({ equity: "", riskPercent: "150", stopPoints: "0" })).sort()).toEqual(["equity", "riskPercent", "stopPoints"]);
    expect(sizeFormProblems({ equity: "100", riskPercent: "1", stopPoints: "5" })).toEqual({});
  });
});

describe("spread cost and swap text", () => {
  it("prices points per lot", () => {
    expect(costOfPoints(gold, "26")).toBe("26.00");
    expect(costOfPoints(gold, "26", "0.5")).toBe("13.00");
    expect(costOfPoints({ ...gold, tick_size: "0" }, "26")).toBeNull();
  });

  it("describes the swap unit and says when a mode is unknown", () => {
    const base = { swap_long: "-7.5", swap_short: "2", currency_base: "XAU", currency_margin: "USD" };
    expect(swapDescription({ ...base, swap_mode: 1 })).toContain("points: long -7.5, short 2");
    expect(swapDescription({ ...base, swap_mode: 0 })).toBe("This symbol has no swap.");
    expect(swapDescription({ ...base, swap_mode: 8 })).toContain("not described");
  });
});
