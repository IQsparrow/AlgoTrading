import { describe, expect, it } from "vitest";
import { MARKETS, buildGuided, defaultsFor, guidedProblems, guidedSummary, ideasFor, offersBoth } from "./guidedBuilder";

describe("guided builder", () => {
  it("starts every market from values that can be built", () => {
    for (const m of MARKETS) {
      const c = defaultsFor(m.id, "x");
      expect(guidedProblems(c)).toEqual([]);
      expect(ideasFor(m.id).length === 0 || ideasFor(m.id).some((i) => i.id === c.idea)).toBe(true);
      expect(guidedSummary(c)).toContain("Stop");
    }
  });

  it("writes a complete intraday document for a stock", () => {
    const dsl = buildGuided(defaultsFor("equity", "Trend"));
    expect(dsl.meta.name).toBe("Trend");
    expect(dsl.context).toMatchObject({ timeframe: "15m", session_filter: { start: "09:15", end: "15:00" }, exit_time: "15:15" });
    expect(dsl.dsl_schema_version).toBe("1.3");
    expect(dsl.entry.conditions).toEqual([{ type: "crossover", left: "ema_9", right: "ema_21", direction: "above" }]);
    expect(dsl.short_entry).toBeUndefined();
  });

  it("uses the idea's own falling-market rules for a short and for a put", () => {
    const short = buildGuided({ ...defaultsFor("futures"), idea: "rsi", direction: "both" });
    expect(short.short_entry?.conditions[0]).toMatchObject({ left: "rsi_14", direction: "below", right: { const: "40" } });
    const put = buildGuided({ ...defaultsFor("option"), idea: "rsi", right: "PE" });
    expect(put.entry.conditions[0]).toMatchObject({ direction: "below", right: { const: "40" } });
    expect(put.option).toEqual({ right: "PE", moneyness: "ATM", expiry: "CURRENT_WEEK" });
    expect(put.short_entry).toBeUndefined();
  });

  it("enters at a fixed time through a one-bar entry window", () => {
    const dsl = buildGuided({ ...defaultsFor("spread"), atTime: "09:20", expiry: "NEXT_WEEK" });
    expect(dsl.context.session_filter).toEqual({ start: "09:20", end: "09:25" });
    expect(dsl.options?.map((l) => l.expiry)).toEqual(["NEXT_WEEK", "NEXT_WEEK"]);
    expect(dsl.dsl_schema_version).toBe("1.5");
  });

  it("writes the premium breakout with the person's own numbers", () => {
    const c = defaultsFor("premium_breakout");
    const dsl = buildGuided({ ...c, breakout: { ...c.breakout, rise: { method: "points", value: "12" } } });
    expect(dsl.dsl_schema_version).toBe("1.8");
    expect(dsl.premium_breakout).toEqual({ reference_time: "09:45", rise: { method: "points", value: "12" }, strike_offset: 0, expiry: "NEXT_WEEK", sides: "both" });
    expect(dsl.indicators).toEqual([]);
  });

  it("keeps Forex free of Indian hours", () => {
    const dsl = buildGuided(defaultsFor("forex"));
    expect(dsl.context.session_filter).toBeNull();
    expect(dsl.context.exit_time).toBeUndefined();
    expect(dsl.context.market_sessions).toEqual(["london", "new_york"]);
    for (const market of ["forex", "option", "spread"] as const) expect(ideasFor(market).map((i) => i.id)).not.toContain("vwap");
    expect(offersBoth(defaultsFor("spread"))).toBe(false);
  });

  it("sizes F&O by capital, so no lot size is assumed", () => {
    for (const market of ["futures", "option", "premium_breakout", "spread"] as const) {
      expect(buildGuided(defaultsFor(market)).risk.position_sizing.method).toBe("percent_capital");
    }
    expect(guidedProblems({ ...defaultsFor("option"), quantity: "101" })).toHaveLength(1);
    expect(guidedSummary(defaultsFor("option"))).toContain("25 % of the capital per trade");
  });

  it("says in words what is wrong", () => {
    const c = defaultsFor("equity");
    expect(guidedProblems({ ...c, entryFrom: "15:00", entryTo: "09:15" })).toHaveLength(1);
    expect(guidedProblems({ ...c, stop: "0", quantity: "abc" })).toHaveLength(2);
    expect(guidedProblems({ ...c, target: "none", targetValue: "" })).toEqual([]);
  });
});
