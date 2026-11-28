import { describe, expect, it } from "vitest";
import type { StrategyDsl } from "../api/types";
import {
  addOptionSelector,
  addRule,
  atrTrailingAvailable,
  bumpVersion,
  fieldId,
  focusTarget,
  issuesFor,
  operandFromText,
  pathOf,
  removeRule,
  rulesView,
  marketSessionsOf,
  setExitTime,
  setIn,
  setMarketSessions,
  setPeriod,
  setRule,
  setRuleKind,
  setTrailing,
  trailingOf,
} from "./strategyForm";

const BASE: StrategyDsl = {
  dsl_schema_version: "1.0",
  meta: { name: "EMA cross + RSI" },
  context: { timeframe: "15m", session_filter: { start: "09:15", end: "15:15" } },
  indicators: [
    { id: "ema_fast", type: "EMA", params: { period: 9 } },
    { id: "rsi14", type: "RSI", params: { period: 14 } },
  ],
  entry: {
    type: "group",
    op: "AND",
    conditions: [
      { type: "crossover", left: "ema_fast", right: "ema_slow", direction: "above" },
      { type: "compare", left: "rsi14", op: ">", right: { const: "50" } },
    ],
  },
  exit: { type: "group", op: "OR", conditions: [{ type: "compare", left: "close", op: "<", right: { const: "0" } }] },
  risk: {
    position_sizing: { method: "percent_capital", value: "10" },
    stop_loss: { method: "percent", value: "1.5" },
  },
};

describe("version and generic edits", () => {
  it("never lowers the version and does not mutate the input", () => {
    const before = JSON.stringify(BASE);
    expect(bumpVersion(BASE, "1.3").dsl_schema_version).toBe("1.3");
    expect(bumpVersion({ ...BASE, dsl_schema_version: "1.3" }, "1.2").dsl_schema_version).toBe("1.3");
    setIn(BASE, ["meta", "name"], "x");
    expect(JSON.stringify(BASE)).toBe(before);
  });

  it("sets and deletes nested values, creating missing parents", () => {
    expect(setIn(BASE, ["risk", "target"], { method: "rr", value: "2" }).risk.target).toEqual({ method: "rr", value: "2" });
    expect(setIn(BASE, ["context", "session_filter"], undefined).context.session_filter).toBeUndefined();
    expect(setIn(BASE, ["option", "right"], "CE").option).toEqual({ right: "CE" });
  });
});

describe("exit time", () => {
  it("sets the value and raises the schema version to 1.3", () => {
    const next = setExitTime(BASE, " 15:15 ");
    expect(next.context.exit_time).toBe("15:15");
    expect(next.dsl_schema_version).toBe("1.3");
  });

  it("clears the key without changing the version", () => {
    const withTime = setExitTime(BASE, "15:15");
    const cleared = setExitTime(withTime, "");
    expect(cleared.context.exit_time).toBeUndefined();
    expect("exit_time" in cleared.context).toBe(false);
    expect(cleared.dsl_schema_version).toBe("1.3");
  });
});

describe("trailing stop", () => {
  it("reads a missing trailing stop as off", () => {
    expect(trailingOf(BASE)).toEqual({ enabled: false, method: "percent", value: "" });
  });

  it("turns on with percent and 1 as defaults, then edits method and value", () => {
    const on = setTrailing(BASE, { enabled: true });
    expect(on.risk.trailing_stop).toEqual({ enabled: true, method: "percent", value: "1" });
    const atr = setTrailing(on, { method: "atr", value: "2.5" });
    expect(atr.risk.trailing_stop).toEqual({ enabled: true, method: "atr", value: "2.5" });
  });

  it("turning off drops the method and value", () => {
    const off = setTrailing(setTrailing(BASE, { enabled: true, method: "atr", value: "2" }), { enabled: false });
    expect(off.risk.trailing_stop).toEqual({ enabled: false });
  });

  it("allows ATR only with an ATR indicator and no option selector", () => {
    expect(atrTrailingAvailable(BASE)).toBe(false);
    const withAtr = setIn(BASE, ["indicators", 2], { id: "atr14", type: "ATR", params: { period: 14 } });
    expect(atrTrailingAvailable(withAtr)).toBe(true);
    expect(atrTrailingAvailable(addOptionSelector(withAtr))).toBe(false);
  });
});

describe("rules", () => {
  it("lists compare and crossover rows with their operators", () => {
    const view = rulesView(BASE, "entry");
    expect(view?.op).toBe("AND");
    expect(view?.rows.map((r) => [r.left, r.op, r.right])).toEqual([["ema_fast", "above", "ema_slow"], ["rsi14", ">", "50"]]);
    expect(rulesView(BASE, "short_entry")).toBeNull();
  });

  it("reads numbers as constants and names as references", () => {
    expect(operandFromText("55")).toEqual({ const: "55" });
    expect(operandFromText("-0.5")).toEqual({ const: "-0.5" });
    expect(operandFromText(" ema_slow ")).toBe("ema_slow");
    expect(operandFromText("1e5")).toBe("1e5");
  });

  it("edits one row at a time", () => {
    const next = setRule(BASE, "entry", 1, { right: "55", op: ">=" });
    expect(next.entry.conditions[1]).toEqual({ type: "compare", left: "rsi14", op: ">=", right: { const: "55" } });
    const cross = setRule(BASE, "entry", 0, { op: "below" });
    expect(cross.entry.conditions[0]).toMatchObject({ type: "crossover", direction: "below" });
    expect(next.entry.conditions[0]).toEqual(BASE.entry.conditions[0]);
  });

  it("switches a row between compare and crossover, adds and removes rows but keeps one", () => {
    expect(setRuleKind(BASE, "entry", 1, "crossover").entry.conditions[1]).toMatchObject({ type: "crossover", direction: "above" });
    expect(setRuleKind(BASE, "entry", 0, "compare").entry.conditions[0]).toMatchObject({ type: "compare", op: ">" });
    expect(addRule(BASE, "exit").exit.conditions).toHaveLength(2);
    expect(removeRule(BASE, "entry", 0).entry.conditions).toHaveLength(1);
    expect(removeRule(BASE, "exit", 0).exit.conditions).toHaveLength(1);
  });

  it("counts nested groups instead of showing them", () => {
    const nested = setIn(BASE, ["entry", "conditions", 2], { type: "group", op: "OR", conditions: [] });
    expect(rulesView(nested, "entry")).toMatchObject({ groups: 1 });
    expect(rulesView(nested, "entry")?.rows).toHaveLength(2);
  });

  it("changes an indicator period and adds an option selector at 1.2", () => {
    expect(setPeriod(BASE, 0, 5).indicators[0].params.period).toBe(5);
    const opt = addOptionSelector(BASE, "PE");
    expect(opt.option).toEqual({ right: "PE", moneyness: "ATM", expiry: "CURRENT_WEEK" });
    expect(opt.dsl_schema_version).toBe("1.2");
  });
});

describe("validator errors next to fields", () => {
  const issues = [
    { path: "context.exit_time", message: "String should match pattern" },
    { path: "risk.trailing_stop", message: "Value error, an enabled trailing stop needs method and value" },
    { path: "entry.conditions[1].right", message: "Unknown reference" },
    { path: "indicators[0].params.period", message: "must be at least 2" },
  ];

  it("builds the bracket paths the validator uses", () => {
    expect(pathOf("entry", "conditions", 1, "right")).toBe("entry.conditions[1].right");
    expect(pathOf("indicators", 0, "params", "period")).toBe("indicators[0].params.period");
  });

  it("matches the exact field and its children", () => {
    expect(issuesFor(issues, "context.exit_time")).toEqual(["String should match pattern"]);
    expect(issuesFor(issues, "entry.conditions[1].right")).toEqual(["Unknown reference"]);
    expect(issuesFor(issues, "entry.conditions[0].right")).toEqual([]);
    expect(issuesFor(issues, "indicators[0].params.period")).toEqual(["must be at least 2"]);
  });

  it("attaches a parent-object error to the child fields it names", () => {
    expect(issuesFor(issues, "risk.trailing_stop.method")).toEqual(["an enabled trailing stop needs method and value"]);
    expect(issuesFor(issues, "risk.trailing_stop.value")).toHaveLength(1);
    expect(issuesFor(issues, "risk.stop_loss.value")).toEqual([]);
  });

  it("finds the field to focus for an issue", () => {
    const ids = [fieldId("risk.trailing_stop.method"), fieldId("context.exit_time")];
    expect(fieldId("entry.conditions[1].right")).toBe("f-entry-conditions-1-right");
    expect(focusTarget(ids, "context.exit_time")).toBe("f-context-exit-time");
    expect(focusTarget(ids, "risk.trailing_stop")).toBe("f-risk-trailing-stop-method");
    expect(focusTarget(ids, "nothing.here")).toBeNull();
  });
});

describe("market sessions", () => {
  it("sets the sessions in a fixed order and raises the schema version to 1.4", () => {
    const next = setMarketSessions(BASE, ["new_york", "tokyo"]);
    expect(next.context.market_sessions).toEqual(["tokyo", "new_york"]);
    expect(next.dsl_schema_version).toBe("1.4");
    expect(marketSessionsOf(next)).toEqual(["tokyo", "new_york"]);
    expect(setMarketSessions({ ...BASE, dsl_schema_version: "1.3" }, ["london"]).dsl_schema_version).toBe("1.4");
  });

  it("keeps a value it does not know and does not mutate the input", () => {
    const before = JSON.stringify(BASE);
    expect(setMarketSessions(BASE, ["london", "mars"]).context.market_sessions).toEqual(["london", "mars"]);
    expect(JSON.stringify(BASE)).toBe(before);
  });

  it("removes the key when none is chosen and leaves the version alone", () => {
    const cleared = setMarketSessions(setMarketSessions(BASE, ["london"]), []);
    expect("market_sessions" in cleared.context).toBe(false);
    expect(cleared.dsl_schema_version).toBe("1.4");
    expect(marketSessionsOf(BASE)).toEqual([]);
  });

  it("keeps other context fields", () => {
    const next = setMarketSessions(setExitTime(BASE, "15:15"), ["sydney"]);
    expect(next.context.exit_time).toBe("15:15");
    expect(next.context.session_filter).toEqual({ start: "09:15", end: "15:15" });
  });
});
