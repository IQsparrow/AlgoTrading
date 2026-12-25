import { describe, expect, it } from "vitest";
import type { OrderFlowCondition, StrategyDsl } from "../api/types";
import { addIndicator, blankDsl, indicatorUses, newRule, operandChoices, removeIndicator, setCondition, setIndicatorParam, setOperand, setShortRules } from "./strategyBuilder";

describe("strategy builder", () => {
  it("gives new indicators readable, unique ids", () => {
    let dsl = addIndicator(addIndicator(blankDsl(), "EMA"), "EMA");
    dsl = addIndicator(dsl, "MACD");
    expect(dsl.indicators.map((i) => i.id)).toEqual(["ema_20", "ema_20_2", "macd_12_26_9"]);
  });

  it("lists MACD outputs, not the bare id", () => {
    const values = operandChoices(addIndicator(blankDsl(), "MACD")).map((c) => c.value);
    expect(values).toContain("macd_12_26_9.signal");
    expect(values).not.toContain("macd_12_26_9");
  });

  it("blocks removing an indicator a rule or an ATR stop uses", () => {
    let dsl = addIndicator(blankDsl(), "ATR");
    dsl = { ...dsl, risk: { ...dsl.risk, stop_loss: { method: "atr", value: "2" } } };
    expect(indicatorUses(dsl, 0)).toEqual(["ATR stop"]);
    expect(removeIndicator(dsl, 0).indicators).toHaveLength(1);
  });

  it("renames an automatic id and its references, but keeps a hand-named one", () => {
    let dsl = setOperand(addIndicator(blankDsl(), "SMA"), ["entry", "conditions", 0], "right", "sma_50");
    dsl = setIndicatorParam(dsl, 0, "period", 200);
    expect(dsl.indicators[0].id).toBe("sma_200");
    expect(dsl.entry.conditions[0]).toMatchObject({ right: "sma_200" });
    const named = { ...dsl, indicators: [{ ...dsl.indicators[0], id: "trend" }] };
    expect(setIndicatorParam(named, 0, "period", 100).indicators[0].id).toBe("trend");
    const two = setIndicatorParam(addIndicator(addIndicator(blankDsl(), "EMA"), "EMA"), 1, "period", 50);
    expect(two.indicators.map((i) => i.id)).toEqual(["ema_20", "ema_50"]);
  });

  it("switches between compare and crossover with one list", () => {
    const cross = setCondition(blankDsl(), ["entry", "conditions", 0], "cross_below");
    expect(cross.entry.conditions[0]).toMatchObject({ type: "crossover", direction: "below" });
    expect(setCondition(cross, ["entry", "conditions", 0], ">=").entry.conditions[0]).toMatchObject({ type: "compare", op: ">=" });
  });

  it("starts a new rule on the last indicator against a number", () => {
    expect(newRule(addIndicator(blankDsl(), "RSI"))).toEqual({ type: "compare", left: "rsi_14", op: ">", right: { const: "" } });
  });

  it("mirrors long rules into short rules", () => {
    const dsl = setShortRules(setCondition(blankDsl(), ["entry", "conditions", 0], "cross_above"), true);
    expect(dsl.short_entry?.conditions[0]).toMatchObject({ direction: "below" });
    expect(dsl.short_exit?.conditions[0]).toMatchObject({ op: ">" });
    expect(dsl.dsl_schema_version).toBe("1.1");
  });

  it("mirrors order-flow rules: the other side, the other direction and the other sign", () => {
    const flow = (metric: string, params: OrderFlowCondition["params"], op?: ">" | "<=", value?: string): OrderFlowCondition => ({ type: "orderflow", metric, params, ...(op ? { op, value } : {}) });
    const mirrored = (c: OrderFlowCondition) => {
      const dsl: StrategyDsl = { ...blankDsl(), dsl_schema_version: "1.7", entry: { type: "group", op: "AND", conditions: [c] } };
      const short = setShortRules(dsl, true);
      expect(short.dsl_schema_version).toBe("1.7");
      return short.short_entry?.conditions[0];
    };
    expect(mirrored(flow("delta", {}, ">", "5"))).toMatchObject({ op: "<", value: "-5" });
    expect(mirrored(flow("cvd_change", { bars: 5 }, "<=", "-2.5"))).toMatchObject({ op: ">=", value: "2.5", params: { bars: 5 } });
    expect(mirrored(flow("vah_distance", {}, ">", "0"))).toMatchObject({ metric: "val_distance", op: "<", value: "0" });
    expect(mirrored(flow("wall_distance", { side: "BID", min_score: 60 }, "<=", "1"))).toMatchObject({ op: "<=", value: "1", params: { side: "ASK", min_score: 60 } });
    expect(mirrored(flow("structure_break", { way: "UP", kind: "BOS" }))).toEqual(flow("structure_break", { way: "DOWN", kind: "BOS" }));
    expect(mirrored(flow("stacked_imbalance", { side: "BUY", min_qty: "0" }))).toEqual(flow("stacked_imbalance", { side: "SELL", min_qty: "0" }));
    expect(mirrored(flow("volume_percentile", { bars: 60 }, ">", "90"))).toMatchObject({ op: ">", value: "90" });
  });
});
