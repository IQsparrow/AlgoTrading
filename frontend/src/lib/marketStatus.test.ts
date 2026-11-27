import { describe, expect, it } from "vitest";
import type { MarketStatus } from "../api/market";
import {
  CALENDAR_WARNING,
  holidayBody,
  isIsoDay,
  marketText,
  modeBadgeFor,
  parseHolidayLines,
  removeHoliday,
  sameHolidays,
  sortHolidays,
  weekdayOf,
} from "./marketStatus";

function status(over: Partial<MarketStatus>): MarketStatus {
  return {
    exchange: "NSE",
    open: false,
    trading_day: true,
    session_open: "09:15",
    session_close: "15:30",
    now_ist: "2026-11-27T10:00:00+05:30",
    closes_at: null,
    next_open_at: null,
    holiday: null,
    holidays_loaded: true,
    live_paper_active: false,
    ...over,
  };
}

describe("marketText", () => {
  it("says when the market closes while it is open", () => {
    const text = marketText(status({ open: true, closes_at: "2026-11-27T15:30:00+05:30" }), false);
    expect(text).toEqual({ text: "NSE open · closes 15:30", tone: "green", warning: null });
  });

  it("shows the closing time in IST even when the instant is sent in UTC", () => {
    const text = marketText(status({ open: true, closes_at: "2026-11-27T10:00:00Z" }), false);
    expect(text.text).toBe("NSE open · closes 15:30");
  });

  it("says when it opens next, with the IST weekday", () => {
    const text = marketText(status({ next_open_at: "2026-11-30T09:15:00+05:30" }), false);
    expect(text).toEqual({ text: "NSE closed · opens Mon 09:15", tone: "grey", warning: null });
    expect(marketText(status({ next_open_at: "2026-11-30T03:45:00Z" }), false).text).toBe(
      "NSE closed · opens Mon 09:15",
    );
  });

  it("falls back to plain closed when no next open is known", () => {
    expect(marketText(status({}), false).text).toBe("NSE closed");
  });

  it("names the holiday", () => {
    const text = marketText(status({ holiday: "Republic Day", next_open_at: "2026-01-27T09:15:00+05:30" }), false);
    expect(text).toEqual({ text: "NSE holiday: Republic Day", tone: "grey", warning: null });
  });

  it("adds the calendar warning whenever holidays were never entered", () => {
    const open = status({ open: true, closes_at: "2026-11-27T15:30:00+05:30", holidays_loaded: false });
    expect(marketText(open, false).warning).toBe(CALENDAR_WARNING);
    expect(marketText(status({ holidays_loaded: false }), false).warning).toBe(
      "Holiday calendar not entered: weekdays are treated as trading days.",
    );
  });

  it("is neutral while loading and when the route fails", () => {
    expect(marketText(null, false).text).toBe("Checking market...");
    expect(marketText(null, true).text).toBe("Market status unavailable");
  });
});

describe("modeBadgeFor", () => {
  it("is PAPER unless the status says a paper-live deployment is active", () => {
    expect(modeBadgeFor(false)).toEqual({ variant: "paper", text: "PAPER" });
    expect(modeBadgeFor(null)).toEqual({ variant: "paper", text: "PAPER" });
    expect(modeBadgeFor(true)).toEqual({ variant: "live-paper", text: "LIVE PAPER" });
  });
});

describe("parseHolidayLines", () => {
  it("reads date and name lines and skips blanks", () => {
    const parsed = parseHolidayLines("2026-01-26 Republic Day\n\n  2026-03-03   Holi  \r\n2026-08-15");
    expect(parsed.errors).toEqual([]);
    expect(parsed.rows).toEqual([
      { day: "2026-01-26", name: "Republic Day" },
      { day: "2026-03-03", name: "Holi" },
      { day: "2026-08-15", name: "" },
    ]);
  });

  it("reports each bad line by number and keeps the good ones", () => {
    const parsed = parseHolidayLines("2026-01-26 Republic Day\n26/01/2026 Republic Day\n2026-02-30 Nope");
    expect(parsed.rows).toEqual([{ day: "2026-01-26", name: "Republic Day" }]);
    expect(parsed.errors).toEqual([
      'Line 2: "26/01/2026" is not a date like 2026-01-26.',
      'Line 3: "2026-02-30" is not a date like 2026-01-26.',
    ]);
  });

  it("does not drop duplicates or weekends; the server reports those", () => {
    const parsed = parseHolidayLines("2026-11-28 Saturday\n2026-11-28 Saturday again");
    expect(parsed.rows).toHaveLength(2);
    expect(parsed.errors).toEqual([]);
  });
});

describe("holiday list helpers", () => {
  const list = [
    { day: "2026-08-15", name: "Independence Day" },
    { day: "2026-01-26", name: "Republic Day" },
  ];

  it("sorts by date, removes one row and compares lists", () => {
    expect(sortHolidays(list).map((h) => h.day)).toEqual(["2026-01-26", "2026-08-15"]);
    expect(removeHoliday(list, 0)).toEqual([list[1]]);
    expect(sameHolidays(list, [...list])).toBe(true);
    expect(sameHolidays(list, removeHoliday(list, 0))).toBe(false);
  });

  it("sends the whole list and leaves out blank names", () => {
    expect(holidayBody([{ day: "2026-01-26", name: " Republic Day " }, { day: "2026-03-03", name: "" }])).toEqual({
      holidays: [{ day: "2026-01-26", name: "Republic Day" }, { day: "2026-03-03" }],
    });
  });

  it("validates dates and names the weekday", () => {
    expect(isIsoDay("2026-02-29")).toBe(false);
    expect(isIsoDay("2028-02-29")).toBe(true);
    expect(weekdayOf("2026-11-28")).toBe("Sat");
    expect(weekdayOf("nope")).toBe("");
  });
});
