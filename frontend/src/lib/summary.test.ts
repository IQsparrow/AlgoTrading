import { describe, expect, it } from "vitest";
import {
  emptyMessage,
  isFutureDay,
  riskEventLabel,
  riskEventsText,
  shiftDay,
  tradesText,
  unrealizedCell,
  unrealizedHint,
} from "./summary";

describe("shiftDay", () => {
  it("moves by whole days across month and year ends", () => {
    expect(shiftDay("2026-11-27", -1)).toBe("2026-11-26");
    expect(shiftDay("2026-11-30", 1)).toBe("2026-12-01");
    expect(shiftDay("2026-12-31", 1)).toBe("2027-01-01");
    expect(shiftDay("2026-03-01", -1)).toBe("2026-02-28");
    expect(shiftDay("2028-03-01", -1)).toBe("2028-02-29");
  });

  it("does not move for zero", () => {
    expect(shiftDay("2026-11-27", 0)).toBe("2026-11-27");
  });
});

describe("isFutureDay", () => {
  it("is true only after today", () => {
    expect(isFutureDay("2026-11-28", "2026-11-27")).toBe(true);
    expect(isFutureDay("2026-11-27", "2026-11-27")).toBe(false);
    expect(isFutureDay("2026-11-26", "2026-11-27")).toBe(false);
  });
});

describe("unrealized", () => {
  it("shows -- with a reason for a past day, and the value for today", () => {
    expect(unrealizedCell({ unrealized_pnl: null })).toBe("--");
    expect(unrealizedHint({ unrealized_pnl: null })).toBe("A past day has no mark price");
    expect(unrealizedCell({ unrealized_pnl: "-120.50" })).toBe("-120.50");
    expect(unrealizedCell({ unrealized_pnl: "0.00" })).toBe("0.00");
    expect(unrealizedHint({ unrealized_pnl: "0.00" })).toBe("");
  });
});

describe("text", () => {
  it("counts repeated risk events", () => {
    expect(riskEventLabel({ rule: "FEED_HALT", count: 1 })).toBe("Feed halt");
    expect(riskEventLabel({ rule: "FEED_HALT", count: 3 })).toBe("Feed halt x3");
  });

  it("says none for a quiet day", () => {
    expect(riskEventsText([])).toBe("none");
    expect(
      riskEventsText([
        { rule: "FEED_HALT", decision: "HALT", count: 2 },
        { rule: "KILL_SWITCH", decision: "INFO", count: 1 },
      ]),
    ).toBe("Feed halt x2, Kill switch");
  });

  it("shows wins and losses next to the trade count", () => {
    expect(tradesText({ trades: 3, wins: 2, losses: 1 })).toBe("3 (2 won, 1 lost)");
    expect(tradesText({ trades: 0, wins: 0, losses: 0 })).toBe("0 (0 won, 0 lost)");
  });

  it("explains an empty live-paper list differently from an empty list", () => {
    expect(emptyMessage("paper-live")).toContain("All filter");
    expect(emptyMessage("all")).toBe("No account to summarise.");
  });
});
