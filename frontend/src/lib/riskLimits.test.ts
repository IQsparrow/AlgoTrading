import { describe, expect, it } from "vitest";
import { validateRiskLimits } from "./paper";

const ok = { maxOrderQty: "2000", maxNotional: "5000000", maxOpenPositions: "5" };

describe("validateRiskLimits", () => {
  it("accepts whole quantities, a notional with up to two decimals, and a position count", () => {
    const result = validateRiskLimits({ ...ok, maxNotional: "1173585.50" });
    expect(result).toEqual({
      ok: true,
      value: { max_order_qty: 2000, max_notional: "1173585.50", max_open_positions: 5 },
    });
  });

  it("refuses a zero or negative notional and more than two decimals", () => {
    for (const maxNotional of ["0", "-5", "1.005", "abc", ""]) {
      expect(validateRiskLimits({ ...ok, maxNotional }).ok).toBe(false);
    }
  });

  it("refuses a fractional or out-of-range order quantity", () => {
    for (const maxOrderQty of ["0", "1.5", "2000000", ""]) {
      expect(validateRiskLimits({ ...ok, maxOrderQty }).ok).toBe(false);
    }
  });

  it("refuses open positions outside 1 to 100", () => {
    for (const maxOpenPositions of ["0", "101", "2.5"]) {
      expect(validateRiskLimits({ ...ok, maxOpenPositions }).ok).toBe(false);
    }
  });
});
