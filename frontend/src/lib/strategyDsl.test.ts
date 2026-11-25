import { describe, expect, it } from "vitest";
import type { StrategyDsl } from "../api/types";
import {
  EMA_RSI_DEFAULTS,
  applyEmaRsiParams,
  conditionLabel,
  dslToGraph,
  parseDsl,
} from "./strategyDsl";

const BASE: StrategyDsl = {
  dsl_schema_version: "1.0",
  meta: { name: "EMA cross + RSI" },
  context: { timeframe: "15m", session_filter: { start: "09:15", end: "15:15" } },
  indicators: [
    { id: "ema_fast", type: "EMA", params: { period: 9 } },
    { id: "ema_slow", type: "EMA", params: { period: 21 } },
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
  exit: {
    type: "group",
    op: "OR",
    conditions: [{ type: "crossover", left: "ema_fast", right: "ema_slow", direction: "below" }],
  },
  risk: {
    position_sizing: { method: "percent_capital", value: "10" },
    stop_loss: { method: "percent", value: "1.5" },
    target: { method: "rr", value: "2" },
  },
};

describe("applyEmaRsiParams", () => {
  it("applies form fields without mutating the base DSL", () => {
    const before = JSON.stringify(BASE);
    const out = applyEmaRsiParams(BASE, {
      ...EMA_RSI_DEFAULTS,
      fastPeriod: 5,
      slowPeriod: 34,
      rsiThreshold: "55",
      timeframe: "5m",
      sessionStart: "09:30",
      sessionEnd: "15:00",
      stopPercent: "2",
      targetRr: "3",
      sizingPercent: "5",
    });

    expect(JSON.stringify(BASE)).toBe(before);
    expect(out.indicators.find((i) => i.id === "ema_fast")?.params.period).toBe(5);
    expect(out.indicators.find((i) => i.id === "ema_slow")?.params.period).toBe(34);
    expect(out.entry.conditions[1]).toEqual({ type: "compare", left: "rsi14", op: ">", right: { const: "55" } });
    expect(out.context.timeframe).toBe("5m");
    expect(out.context.session_filter).toEqual({ start: "09:30", end: "15:00" });
    expect(out.risk.stop_loss.value).toBe("2");
    expect(out.risk.target).toEqual({ method: "rr", value: "3" });
    expect(out.risk.position_sizing.value).toBe("5");
  });
});

describe("dslToGraph", () => {
  it("builds indicator, rule, order and risk nodes with dataflow edges", () => {
    const graph = dslToGraph(BASE);
    const ids = graph.nodes.map((n) => n.id);

    expect(ids).toEqual(
      expect.arrayContaining([
        "ind:ema_fast",
        "ind:ema_slow",
        "ind:rsi14",
        "rule:entry.0",
        "rule:entry.1",
        "rule:exit.0",
        "order:entry",
        "order:exit",
        "risk",
      ]),
    );
    const has = (source: string, target: string) =>
      graph.edges.some((e) => e.source === source && e.target === target);
    expect(has("ind:ema_fast", "rule:entry.0")).toBe(true);
    expect(has("ind:ema_slow", "rule:entry.0")).toBe(true);
    expect(has("ind:rsi14", "rule:entry.1")).toBe(true);
    expect(has("rule:entry.0", "order:entry")).toBe(true);
    expect(has("rule:entry.1", "order:entry")).toBe(true);
    expect(has("rule:exit.0", "order:exit")).toBe(true);
  });

  it("adds a price source node for price operands", () => {
    const dsl: StrategyDsl = {
      ...BASE,
      entry: {
        type: "group",
        op: "AND",
        conditions: [{ type: "compare", left: "close", op: ">", right: "ema_slow" }],
      },
    };
    const graph = dslToGraph(dsl);
    expect(graph.nodes.some((n) => n.id === "price:close" && n.kind === "source")).toBe(true);
    expect(graph.edges.some((e) => e.source === "price:close" && e.target === "rule:entry.0")).toBe(true);
  });

  it("nests group rules under their parent rule node", () => {
    const dsl: StrategyDsl = {
      ...BASE,
      entry: {
        type: "group",
        op: "OR",
        conditions: [
          {
            type: "group",
            op: "AND",
            conditions: [{ type: "compare", left: "rsi14", op: "<", right: { const: "30" } }],
          },
        ],
      },
    };
    const graph = dslToGraph(dsl);
    expect(graph.edges.some((e) => e.source === "rule:entry.0.0" && e.target === "rule:entry.0")).toBe(true);
    expect(graph.edges.some((e) => e.source === "rule:entry.0" && e.target === "order:entry")).toBe(true);
  });
});

describe("conditionLabel", () => {
  it("formats compare, crossover and group conditions", () => {
    expect(conditionLabel({ type: "compare", left: "rsi14", op: ">", right: { const: "50" } })).toBe("rsi14 > 50");
    expect(
      conditionLabel({ type: "crossover", left: "ema_fast", right: "ema_slow", direction: "above" }),
    ).toBe("ema_fast crosses above ema_slow");
    expect(conditionLabel({ type: "group", op: "OR", conditions: [] })).toBe("OR group (0)");
  });
});

describe("parseDsl", () => {
  it("parses valid JSON and reports invalid JSON", () => {
    expect(parseDsl('{"a":1}')).toEqual({ ok: true, dsl: { a: 1 } });
    const bad = parseDsl("{not json");
    expect(bad.ok).toBe(false);
  });
});
