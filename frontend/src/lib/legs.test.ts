import { describe, expect, it } from "vitest";
import { ApiError } from "../api/client";
import type { StrategyDsl } from "../api/types";
import {
  addLeg, addPartialStep, backtestOnlyText, refusalMessage, applyPreset, backtestOnlyFeatures, partialMethods, remainderPercent, remainderText, removeLeg, removePartialStep, setLeg, setLegs,
  setMoveStopToEntry, setPartialEnabled, setPartialStep, usesVersion15,
} from "./legs";

const base = (): StrategyDsl => ({
  dsl_schema_version: "1.0",
  meta: { name: "x" },
  context: { timeframe: "5m", session_filter: null },
  indicators: [{ id: "ema9", type: "EMA", params: { period: 9 } }],
  entry: { type: "group", op: "AND", conditions: [] },
  exit: { type: "group", op: "OR", conditions: [] },
  risk: { position_sizing: { method: "fixed_qty", value: "50" }, stop_loss: { method: "atr", value: "2" }, target: { method: "rr", value: "2" }, trailing_stop: { enabled: true, method: "percent", value: "1" } },
});

describe("option legs", () => {
  it("fills a preset, replaces the single selector, and bumps the version to 1.5", () => {
    const withSelector = { ...base(), option: { right: "CE" as const, moneyness: "ATM", expiry: "CURRENT_WEEK" as const }, dsl_schema_version: "1.2" };
    const next = applyPreset(withSelector, "iron_condor");
    expect(next.option).toBeUndefined();
    expect(next.options).toHaveLength(4);
    expect(next.options?.map((l) => `${l.action} ${l.right} ${l.moneyness}`)).toEqual(["SELL CE ATM+1", "BUY CE ATM+3", "SELL PE ATM-1", "BUY PE ATM-3"]);
    expect(next.dsl_schema_version).toBe("1.5");
  });

  it("moves stop and target to percent, turns off trailing and partial exits, and keeps the values", () => {
    const next = setLegs({ ...setPartialEnabled(base(), true) }, [{ action: "BUY", right: "CE", moneyness: "ATM", expiry: "CURRENT_WEEK", ratio: 1 }, { action: "SELL", right: "CE", moneyness: "ATM+2", expiry: "CURRENT_WEEK", ratio: 1 }]);
    expect(next.risk.stop_loss).toEqual({ method: "percent", value: "2" });
    expect(next.risk.target).toEqual({ method: "percent", value: "2" });
    expect(next.risk.trailing_stop).toEqual({ enabled: false });
    expect(next.risk.partial_exits).toBeUndefined();
  });

  it("keeps percent and points as they are", () => {
    const doc = { ...base(), risk: { ...base().risk, stop_loss: { method: "points", value: "10" }, target: { method: "percent", value: "30" } } };
    const next = applyPreset(doc, "vertical");
    expect(next.risk.stop_loss.method).toBe("points");
    expect(next.risk.target?.method).toBe("percent");
  });

  it("edits, adds up to four legs, removes, and falls back from 1.5 when the legs go", () => {
    let doc = applyPreset(base(), "vertical");
    doc = setLeg(doc, 1, { moneyness: "ATM+3", ratio: 2 });
    expect(doc.options?.[1]).toMatchObject({ moneyness: "ATM+3", ratio: 2 });
    doc = addLeg(addLeg(doc));
    expect(doc.options).toHaveLength(4);
    expect(addLeg(doc).options).toHaveLength(4);
    expect(removeLeg(doc, 0).options).toHaveLength(3);
    const cleared = setLegs(doc, null);
    expect(cleared.options).toBeUndefined();
    expect(cleared.dsl_schema_version).toBe("1.4");
    expect(base().options).toBeUndefined();
  });

  it("does not touch the document when it is not using legs", () => {
    expect(setLeg(base(), 0, { ratio: 3 })).toEqual(base());
    expect(removeLeg(base(), 0)).toEqual(base());
  });
});

describe("partial exits", () => {
  it("starts with one step at 1R for half, bumps to 1.5, and turning it off returns to 1.4", () => {
    const on = setPartialEnabled(base(), true);
    expect(on.risk.partial_exits).toEqual({ steps: [{ method: "rr", value: "1", close_percent: "50" }], move_stop_to_entry: false });
    expect(on.dsl_schema_version).toBe("1.5");
    const off = setPartialEnabled(on, false);
    expect(off.risk.partial_exits).toBeUndefined();
    expect(off.dsl_schema_version).toBe("1.4");
  });

  it("uses percent with the single option selector", () => {
    const doc = { ...base(), option: { right: "CE" as const, moneyness: "ATM", expiry: "CURRENT_WEEK" as const } };
    expect(setPartialEnabled(doc, true).risk.partial_exits?.steps[0]?.method).toBe("percent");
  });

  it("adds up to three steps with the next level, edits, removes, and drops the block at no steps", () => {
    let doc = setPartialEnabled(base(), true);
    doc = addPartialStep(doc);
    doc = setPartialStep(doc, 1, { value: "2.5" });
    doc = addPartialStep(doc);
    expect(doc.risk.partial_exits?.steps.map((s) => [s.value, s.close_percent])).toEqual([["1", "50"], ["2.5", "25"], ["3.5", "25"]]);
    expect(addPartialStep(doc).risk.partial_exits?.steps).toHaveLength(3);
    expect(removePartialStep(doc, 0).risk.partial_exits?.steps).toHaveLength(2);
    const none = removePartialStep(setPartialEnabled(base(), true), 0);
    expect(none.risk.partial_exits).toBeUndefined();
    expect(setMoveStopToEntry(doc, true).risk.partial_exits?.move_stop_to_entry).toBe(true);
    expect(setMoveStopToEntry(base(), true)).toEqual(base());
  });

  it("lists the allowed methods: percent and rr only with the selector, ATR only with an ATR indicator", () => {
    const state = (doc: StrategyDsl) => Object.fromEntries(partialMethods(doc).map((m) => [m.value, m.disabled === true]));
    expect(state(base())).toEqual({ rr: false, percent: false, points: false, atr: true });
    expect(state({ ...base(), indicators: [{ id: "atr", type: "ATR", params: { period: 14 } }] }).atr).toBe(false);
    expect(state({ ...base(), option: { right: "CE", moneyness: "ATM", expiry: "CURRENT_WEEK" } })).toEqual({ rr: false, percent: false, points: true, atr: true });
  });

  it("shows how much stays for the target and stop, with exact decimals", () => {
    const steps = (...shares: string[]) => shares.map((close_percent) => ({ method: "rr", value: "1", close_percent }));
    expect(remainderPercent(steps("50", "25"))).toBe("25");
    expect(remainderText(steps("50", "25"))).toBe("25 % stays for the target / stop");
    expect(remainderText(steps("33.3", "33.3", "33.3"))).toBe("0.1 % stays for the target / stop");
    expect(remainderText(steps("60", "40"))).toBe("The shares must add up to less than 100 %.");
    expect(remainderText(steps("abc"))).toBe("Enter each share as a plain number.");
  });
});

describe("backtest-only marking", () => {
  it("names the features in the API's words", () => {
    expect(backtestOnlyFeatures(base())).toEqual([]);
    expect(backtestOnlyFeatures(setPartialEnabled(base(), true))).toEqual(["partial exits"]);
    expect(backtestOnlyFeatures(applyPreset(setPartialEnabled(base(), true), "straddle"))).toEqual(["multi-leg options"]);
    expect(backtestOnlyFeatures(undefined)).toEqual([]);
    expect(usesVersion15(applyPreset(base(), "straddle"))).toBe(true);
    expect(usesVersion15(base())).toBe(false);
  });
});

describe("the backtest-only refusal", () => {
  const refusal = new ApiError(422, "BACKTEST_ONLY_FEATURE", "this strategy uses partial exits, which run in the Indian backtest only; paper trading does not support them yet (docs/28)", { features: ["partial exits"] });

  it("is put in plain words with the features and where to go instead", () => {
    expect(backtestOnlyText(refusal)).toBe("Backtest only: this strategy uses partial exits, which run in the Indian backtest only; paper trading does not support them yet (docs/28). Used here: partial exits. Run it from Backtests instead.");
    expect(backtestOnlyText(new ApiError(422, "BACKTEST_ONLY_FEATURE", "x", { features: ["partial exits", "multi-leg options"] }))).toContain("Used here: partial exits, multi-leg options.");
    expect(backtestOnlyText(new ApiError(422, "BACKTEST_ONLY_FEATURE", "x"))).toBe("Backtest only: x. Run it from Backtests instead.");
  });

  it("is null for any other error, which keeps its own message", () => {
    expect(backtestOnlyText(new ApiError(422, "VALIDATION_ERROR", "bad"))).toBeNull();
    expect(backtestOnlyText(new Error("boom"))).toBeNull();
    expect(refusalMessage(new Error("boom"))).toBe("boom");
    expect(refusalMessage(refusal)).toContain("Backtest only:");
  });
});
