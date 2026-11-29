import { describe, expect, it } from "vitest";
import type { BacktestRun } from "../api/types";
import { configRows, decimalDifference, differingInputs, formatMetric, metricRows } from "./compare";

const run = (over: Partial<BacktestRun> & { metrics?: Record<string, string | number | null> } = {}): BacktestRun => ({
  id: "r", strategy_version_id: "v1", instrument_id: "i1", timeframe: "15m", from_ts: "2026-01-01T00:00:00+00:00", to_ts: "2026-02-01T00:00:00+00:00",
  status: "SUCCEEDED", cost_model: { model_id: "m", rates_as_of: "2026-01-01", rates_status: "OK" }, config: { initial_capital: "100000", slippage_bps: "5" },
  data_snapshot: { bars_in_range: 100, candles_sha256: "abc" }, result_sha256: "h1", premium_source: null, created_at: "", finished_at: "",
  metrics: { net_pnl: "100.10", net_return: "0.05", max_drawdown: "0.02", total_costs: "5", number_of_trades: 4 }, costs_itemized: {}, ...over,
} as unknown as BacktestRun);

const names = { version: (r: BacktestRun) => r.strategy_version_id, instrument: (r: BacktestRun) => r.instrument_id };

describe("decimalDifference", () => {
  it("subtracts exactly, with no float error", () => {
    expect(decimalDifference("0.1", "0.3")).toBe("0.2");
    expect(decimalDifference("100.10", "99.95")).toBe("-0.15");
    expect(decimalDifference("-5", "5")).toBe("10");
  });
  it("is null when a side is missing or not a decimal", () => {
    expect(decimalDifference(null, "1")).toBeNull();
    expect(decimalDifference("x", "1")).toBeNull();
  });
});

describe("formatMetric", () => {
  it("formats by kind and shows a dash for missing values", () => {
    expect(formatMetric("money", "1234.5")).toBe("1,234.50");
    expect(formatMetric("percent", "0.0512")).toBe("5.12%");
    expect(formatMetric("count", 12)).toBe("12");
    expect(formatMetric("money", null)).toBe("--");
  });
});

describe("metricRows", () => {
  const rows = (a: Record<string, string | number | null>, b: Record<string, string | number | null>) =>
    metricRows([run({ metrics: a }), run({ metrics: b })]);
  const row = (list: ReturnType<typeof metricRows>, key: string) => list.find((r) => r.spec.key === key)!;

  it("marks the higher value best for returns and the lower for drawdown and costs", () => {
    const list = rows({ net_pnl: "100", max_drawdown: "0.05", total_costs: "9" }, { net_pnl: "250", max_drawdown: "0.02", total_costs: "4" });
    expect(row(list, "net_pnl").cells.map((c) => c.best)).toEqual([false, true]);
    expect(row(list, "max_drawdown").cells.map((c) => c.best)).toEqual([false, true]);
    expect(row(list, "total_costs").cells.map((c) => c.best)).toEqual([false, true]);
  });
  it("shows the exact change from the first run on later runs only", () => {
    const list = rows({ net_pnl: "100.10" }, { net_pnl: "250.25", });
    expect(row(list, "net_pnl").cells.map((c) => c.delta)).toEqual(["", "+150.15"]);
  });
  it("shows a loss relative to the first run without a plus sign", () => {
    const list = rows({ net_pnl: "100" }, { net_pnl: "40" });
    expect(row(list, "net_pnl").cells[1].delta).toBe("−60.00");
  });
  it("marks nothing best on a tie, for counts, or when a value is missing", () => {
    const list = rows({ net_pnl: "100", number_of_trades: 3 }, { net_pnl: "100", number_of_trades: 9 });
    expect(row(list, "net_pnl").cells.some((c) => c.best)).toBe(false);
    expect(row(list, "number_of_trades").cells.some((c) => c.best)).toBe(false);
    const missing = rows({ net_pnl: "100" }, {});
    expect(row(missing, "net_pnl").cells.map((c) => [c.text, c.delta, c.best])).toEqual([["100.00", "", true], ["--", "", false]]);
  });
});

describe("configRows", () => {
  it("flags only the inputs that differ", () => {
    const rows = configRows([run(), run({ timeframe: "5m", result_sha256: "h2" })], names);
    expect(differingInputs(rows)).toEqual(["Timeframe"]);
  });
  it("reports identical set-ups as no differences", () => {
    expect(differingInputs(configRows([run(), run()], names))).toEqual([]);
  });
  it("treats a different cost-model rate date as a difference", () => {
    const other = run({ cost_model: { model_id: "m", rates_as_of: "2026-03-01", rates_status: "OK" } as never });
    expect(differingInputs(configRows([run(), other], names))).toEqual(["Cost model"]);
  });
});
