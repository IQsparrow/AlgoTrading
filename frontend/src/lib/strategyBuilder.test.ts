import { describe, expect, it } from "vitest";
import { addIndicator, addRuleRow, blankDsl, indicatorUses, operandChoices, removeIndicator, setCondition, setIndicatorParam, setOperand, setShortRules } from "./strategyBuilder";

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
    let dsl = setOperand(addIndicator(blankDsl(), "SMA"), "entry", 0, "right", "sma_50");
    dsl = setIndicatorParam(dsl, 0, "period", 200);
    expect(dsl.indicators[0].id).toBe("sma_200");
    expect(dsl.entry.conditions[0]).toMatchObject({ right: "sma_200" });
    const named = { ...dsl, indicators: [{ ...dsl.indicators[0], id: "trend" }] };
    expect(setIndicatorParam(named, 0, "period", 100).indicators[0].id).toBe("trend");
    const two = setIndicatorParam(addIndicator(addIndicator(blankDsl(), "EMA"), "EMA"), 1, "period", 50);
    expect(two.indicators.map((i) => i.id)).toEqual(["ema_20", "ema_50"]);
  });

  it("switches between compare and crossover with one list", () => {
    const cross = setCondition(blankDsl(), "entry", 0, "cross_below");
    expect(cross.entry.conditions[0]).toMatchObject({ type: "crossover", direction: "below" });
    expect(setCondition(cross, "entry", 0, ">=").entry.conditions[0]).toMatchObject({ type: "compare", op: ">=" });
  });

  it("starts a new rule on the last indicator against a number", () => {
    const dsl = addRuleRow(addIndicator(blankDsl(), "RSI"), "entry");
    expect(dsl.entry.conditions[1]).toEqual({ type: "compare", left: "rsi_14", op: ">", right: { const: "" } });
  });

  it("mirrors long rules into short rules", () => {
    const dsl = setShortRules(setCondition(blankDsl(), "entry", 0, "cross_above"), true);
    expect(dsl.short_entry?.conditions[0]).toMatchObject({ direction: "below" });
    expect(dsl.short_exit?.conditions[0]).toMatchObject({ op: ">" });
    expect(dsl.dsl_schema_version).toBe("1.1");
  });
});
