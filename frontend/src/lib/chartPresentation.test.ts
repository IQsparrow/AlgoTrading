import { describe, expect, it } from "vitest";
import type { CandleRow } from "../api/types";
import { toBars } from "./candles";
import { displayBars } from "./chartPresentation";

describe("Chart display prices", () => {
  it("preserves all numeric chart data and retains exact API strings", () => {
    const rows: CandleRow[] = [["2026-11-27T04:00:00Z", "100", "110", "90", "9007199254740993.11", "20", null, []]];
    const bars = displayBars(rows);
    expect(bars[0].closeText).toBe("9007199254740993.11");
    expect(bars[0]).toMatchObject(toBars(rows)[0]);
  });
  it("keeps sorting, last-row-wins, and empty series behavior", () => {
    const rows: CandleRow[] = [
      ["2026-11-28T04:00:00Z", "0", "0", "0", "0.00", "0", null, []],
      ["2026-11-27T04:00:00Z", "100", "110", "90", "100.1", "20", null, []],
      ["2026-11-27T04:00:00Z", "100", "110", "90", "100.2", "20", null, []],
    ];
    expect(displayBars(rows).map((bar) => bar.closeText)).toEqual(["100.2", "0.00"]);
    expect(displayBars([])).toEqual([]);
  });
});