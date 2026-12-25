import { describe, expect, it } from "vitest";
import type { CheckedBar } from "../api/orderflowStrategy";
import { FLOW_METRICS } from "../test/flowMetrics";
import { cameToHold, describeRule, newFlowCondition, usesOrderFlow } from "./orderflowRules";
import { addIndicator, blankDsl } from "./strategyBuilder";

const metric = (id: string) => FLOW_METRICS.find((m) => m.id === id)!;

describe("order-flow rules", () => {
  it("starts a condition that is complete as it stands", () => {
    expect(newFlowCondition(metric("volume_percentile"))).toEqual({ type: "orderflow", metric: "volume_percentile", params: { bars: 60 }, op: ">", value: "90" });
    expect(newFlowCondition(metric("stacked_imbalance"))).toEqual({ type: "orderflow", metric: "stacked_imbalance", params: { side: "BUY", row: 10, ratio: 3, min_qty: "0" } });
  });

  it("says each rule in words", () => {
    const dsl = addIndicator(blankDsl(), "EMA");
    const say = (c: Parameters<typeof describeRule>[0]) => describeRule(c, dsl, FLOW_METRICS);
    expect(say({ ...newFlowCondition(metric("delta")), value: "5" })).toBe("Delta is above 5 ounces");
    expect(say(newFlowCondition(metric("volume_percentile")))).toBe("Volume rank (60 bars) is above 90%");
    expect(say(newFlowCondition(metric("stacked_imbalance")))).toBe("Stacked imbalance (buyers, 10 ticks, times the other side 3)");
    expect(say({ type: "orderflow", metric: "wall_distance", params: { side: "ASK", min_score: 60 }, op: "<=", value: "2" })).toBe("Distance to the nearest wall (sell wall, score from 60) is at or below 2 USDT");
    expect(say({ type: "crossover", left: "close", right: "ema_20", direction: "above" })).toBe("Close price crosses above EMA 20");
    expect(say({ type: "compare", left: "close", op: ">", right: { const: "4000" } })).toBe("Close price is above 4000");
    expect(say({ type: "orderflow", metric: "not_yet_known", params: {} })).toBe("not yet known");
  });

  it("finds order flow inside groups only when it is there", () => {
    const dsl = blankDsl();
    expect(usesOrderFlow(dsl)).toBe(false);
    dsl.exit.conditions.push({ type: "group", op: "OR", conditions: [newFlowCondition(metric("delta"))] });
    expect(usesOrderFlow(dsl)).toBe(true);
  });

  it("lists only the bars at which rules came to hold, newest first", () => {
    const bar = (n: number, long_entry: boolean, long_exit = false): CheckedBar => ({ time: `t${n}`, known: "", close: null, complete: true, in_session: true, long_entry, long_exit, short_entry: null, short_exit: null });
    const bars = [bar(0, true), bar(1, true), bar(2, false), bar(3, true, true), bar(4, true, true)];
    expect(cameToHold(bars).map((r) => [r.bar.time, r.sides])).toEqual([["t3", ["long_entry", "long_exit"]]]);
  });
});
