import { describe, expect, it } from "vitest";
import type { SweepRow } from "../api/sweeps";
import type { StrategyDsl } from "../api/types";
import { applyRowValues, combinationCount, expandRange, gridProblem, holdsOutOfSample, parseValues, premiumBadge, splitPercentFromHoldout, sweepIsSynthetic, sweepableParams } from "./sweep";

const dsl = {
  dsl_schema_version: "1.3",
  indicators: [
    { id: "ema_fast", type: "EMA", params: { period: 9 } },
    { id: "rsi14", type: "RSI", params: { period: 14 } },
  ],
  entry: { type: "group", op: "AND", conditions: [
    { type: "crossover", left: "ema_fast", right: "ema_slow", direction: "above" },
    { type: "compare", left: "rsi14", op: ">", right: { const: "50" } },
  ] },
  exit: { type: "group", op: "OR", conditions: [{ type: "compare", left: "rsi14", op: "<", right: { const: "40" } }] },
  risk: {
    position_sizing: { method: "percent_capital", value: "10" },
    stop_loss: { method: "percent", value: "1.5" },
    target: { method: "rr", value: "2" },
    trailing_stop: { enabled: false },
    max_daily_loss: "5000",
  },
} as unknown as StrategyDsl;

describe("sweepable values", () => {
  it("lists indicator settings, risk values and rule constants with what is stored", () => {
    const found = Object.fromEntries(sweepableParams(dsl).map((p) => [p.path, p]));
    expect(Object.keys(found)).toEqual([
      "indicators.ema_fast.params.period", "indicators.rsi14.params.period",
      "risk.position_sizing.value", "risk.stop_loss.value", "risk.target.value", "risk.max_daily_loss",
      "entry.conditions[1].right.const", "exit.conditions[0].right.const",
    ]);
    expect(found["indicators.ema_fast.params.period"]).toMatchObject({ stored: "9", whole: true });
    expect(found["risk.stop_loss.value"]).toMatchObject({ stored: "1.5", whole: false });
    expect(found["entry.conditions[1].right.const"]?.label).toBe("Entry rule 2, right value");
  });

  it("finds constants inside nested groups and ignores what a sweep cannot change", () => {
    const nested = { entry: { conditions: [{ type: "group", conditions: [{ left: { const: "1" }, right: "x" }] }] }, indicators: [{ id: "BAD ID", params: { period: 5 } }, { id: "ok", params: { mode: "fast", length: 2.5 } }] };
    expect(sweepableParams(nested).map((p) => p.path)).toEqual(["entry.conditions[0].conditions[0].left.const"]);
    expect(sweepableParams(null)).toEqual([]);
    expect(sweepableParams({ risk: { trailing_stop: { enabled: false } } })).toEqual([]);
  });
});

describe("parsing values", () => {
  it("returns whole numbers for indicators and plain decimal text for the rest, never floats", () => {
    expect(parseValues("8, 9 10", true)).toEqual({ ok: true, values: [8, 9, 10] });
    expect(parseValues("1.5, 2, 0.25", false)).toEqual({ ok: true, values: ["1.5", "2", "0.25"] });
    expect(parseValues("1.50", false)).toEqual({ ok: true, values: ["1.5"] });
  });

  it("refuses repeats, non-numbers, decimals for an indicator, and too many values", () => {
    expect(parseValues("1, 1.0", false)).toEqual({ ok: false, error: '"1.0" is repeated.' });
    expect(parseValues("a", false).ok).toBe(false);
    expect(parseValues("1e3", false).ok).toBe(false);
    expect(parseValues("9.5", true)).toEqual({ ok: false, error: '"9.5": an indicator setting takes whole numbers.' });
    expect(parseValues("", false)).toEqual({ ok: false, error: "Enter at least one value." });
    expect(parseValues("1,2,3,4,5,6,7,8,9,10,11", false).ok).toBe(false);
  });

  it("expands from, to and step with exact decimals", () => {
    expect(expandRange("0.5", "1.5", "0.5", false)).toEqual({ ok: true, values: ["0.5", "1", "1.5"] });
    expect(expandRange("0.1", "0.4", "0.1", false)).toEqual({ ok: true, values: ["0.1", "0.2", "0.3", "0.4"] });
    expect(expandRange("5", "15", "5", true)).toEqual({ ok: true, values: [5, 10, 15] });
  });

  it("refuses a bad range", () => {
    expect(expandRange("1", "0", "1", false).ok).toBe(false);
    expect(expandRange("1", "2", "0", false).ok).toBe(false);
    expect(expandRange("x", "2", "1", false).ok).toBe(false);
    expect(expandRange("1", "100", "1", false)).toEqual({ ok: false, error: "That range has more than 10 values; widen the step." });
    expect(expandRange("5", "10", "2.5", true).ok).toBe(false);
  });
});

describe("the grid and the split", () => {
  it("counts combinations and blocks a grid over 100, repeats and empty rows", () => {
    expect(combinationCount([])).toBe(0);
    expect(combinationCount([3, 4, 5])).toBe(60);
    expect(gridProblem([])).toBe("Add a parameter to sweep.");
    expect(gridProblem([{ path: "", count: 2 }])).toBe("Choose a value to sweep for every row.");
    expect(gridProblem([{ path: "a", count: 2 }, { path: "a", count: 2 }])).toBe("Each value can be swept once.");
    expect(gridProblem([{ path: "a", count: 10 }, { path: "b", count: 11 }])).toBe("110 combinations is over the limit of 100.");
    expect(gridProblem([{ path: "a", count: 10 }, { path: "b", count: 10 }])).toBeNull();
  });

  it("turns the hold-out into the split percent, within 10 to 90", () => {
    expect(splitPercentFromHoldout("30")).toEqual({ ok: true, percent: 70 });
    expect(splitPercentFromHoldout("10")).toEqual({ ok: true, percent: 90 });
    expect(splitPercentFromHoldout("9").ok).toBe(false);
    expect(splitPercentFromHoldout("91").ok).toBe(false);
    expect(splitPercentFromHoldout("2.5").ok).toBe(false);
  });
});

const part = (net: string | null) => ({ net_return: net, net_pnl: null, final_equity: null, max_drawdown: null, win_rate: null, profit_factor: null, expectancy: null, sharpe_like: null, total_costs: null, trades: 3, result_sha256: "h" });
const row = (inNet: string, outNet: string | null, refused: SweepRow["refused"] = null): SweepRow => ({
  index: 0, rank: 1, out_of_sample_rank: 1, params: {}, in_sample: part(inNet), out_of_sample: part(outNet), refused,
});

describe("judging a row", () => {
  it("highlights only rows that also made money out of sample", () => {
    expect(holdsOutOfSample(row("0.2", "0.01"))).toBe(true);
    expect(holdsOutOfSample(row("0.2", "-0.01"))).toBe(false);
    expect(holdsOutOfSample(row("0.2", "0"))).toBe(false);
    expect(holdsOutOfSample(row("0.2", null))).toBe(false);
    expect(holdsOutOfSample(row("0.2", "0.01", { stage: "validation", reason: "x" }))).toBe(false);
  });

  it("calls a result synthetic unless the data says it is not", () => {
    expect(sweepIsSynthetic("synthetic")).toBe(true);
    expect(sweepIsSynthetic("fx_synthetic")).toBe(true);
    expect(sweepIsSynthetic("")).toBe(true);
    expect(sweepIsSynthetic("live")).toBe(false);
  });
});

describe("using a row's values", () => {
  it("writes them into a copy without touching the original, and keeps types", () => {
    const next = applyRowValues(dsl, { "indicators.ema_fast.params.period": 12, "risk.stop_loss.value": "2", "entry.conditions[1].right.const": "55" }) as unknown as typeof dsl & { indicators: { params: { period: number } }[]; risk: { stop_loss: { value: string } }; entry: { conditions: { right: { const: string } }[] } };
    expect(next.indicators[0]?.params.period).toBe(12);
    expect(next.risk.stop_loss.value).toBe("2");
    expect(next.entry.conditions[1]?.right.const).toBe("55");
    expect(next.indicators[1]?.params.period).toBe(14);
    expect((dsl as unknown as { indicators: { params: { period: number } }[] }).indicators[0]?.params.period).toBe(9);
  });
});

describe("premium badge", () => {
  it("is absent for a run with no option, and says model premiums are not exchange prices", () => {
    expect(premiumBadge(null)).toBeNull();
    expect(premiumBadge(undefined)).toBeNull();
    const model = premiumBadge({ source: "MODEL", label: "Model premiums", reason: "No stored contract candles." });
    expect(model).toMatchObject({ text: "MODEL PREMIUMS", real: false, tooltip: "Model premiums" });
    expect(model?.detail).toBe("No stored contract candles. Model premiums are not exchange prices.");
    const real = premiumBadge({ source: "REAL", label: "Real premiums", note: "Fills came from stored candles." });
    expect(real).toMatchObject({ text: "REAL PREMIUMS", real: true, detail: "Fills came from stored candles." });
  });
});
