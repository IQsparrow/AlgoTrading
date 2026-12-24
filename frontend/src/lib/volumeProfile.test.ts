import { describe, expect, it } from "vitest";
import { volumeProfile } from "./volumeProfile";

describe("volume profile", () => {
  it("spreads each bar's volume evenly over its range (worked example)", () => {
    // Prices 100 to 104 in four rows of 1. Bar A: 100-104, volume 400 -> 100 per row.
    // Bar B: 101-103, volume 200 -> 100 each to rows 1 and 2. Bar C: one price 102.5, volume 50 -> row 2.
    const profile = volumeProfile([
      { low: 100, high: 104, volume: 400 },
      { low: 101, high: 103, volume: 200 },
      { low: 102.5, high: 102.5, volume: 50 },
    ], 4);
    expect(profile?.rows.map((r) => [r.low, r.high, r.volume])).toEqual([[100, 101, 100], [101, 102, 200], [102, 103, 250], [103, 104, 100]]);
    expect(profile?.total).toBe(650);
    expect(profile?.poc).toBe(2);
    // 70 % of 650 is 455: the busiest row (250) plus its larger neighbour below (200) is 450, still short, so the
    // upper neighbour (100) joins: rows 1 to 3 hold 550.
    expect([profile?.valueLow, profile?.valueHigh]).toEqual([1, 3]);
  });

  it("takes the upper neighbour on a tie and stops at the value share", () => {
    const profile = volumeProfile([{ low: 0, high: 1, volume: 10 }, { low: 1, high: 2, volume: 60 }, { low: 2, high: 3, volume: 10 }, { low: 3, high: 4, volume: 20 }], 4);
    expect(profile?.poc).toBe(1);
    expect([profile?.valueLow, profile?.valueHigh]).toEqual([1, 2]);
  });

  it("gives one row when every bar sits at one price, and nothing without volume", () => {
    const flat = volumeProfile([{ low: 50, high: 50, volume: 5 }, { low: 50, high: 50, volume: 7 }]);
    expect(flat?.rows).toHaveLength(1);
    expect(flat?.rows[0].volume).toBe(12);
    expect(volumeProfile([])).toBeNull();
    expect(volumeProfile([{ low: 1, high: 2, volume: 0 }])).toBeNull();
  });
});
