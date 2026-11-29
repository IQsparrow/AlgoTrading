import type { BacktestRun } from "../api/types";
import { compareDecimals, formatMoney, formatPercent, sumDecimalStrings } from "./format";

export type MetricKind = "money" | "percent" | "ratio" | "count";
export type Direction = "higher" | "lower" | "none";

export interface MetricSpec {
  key: string;
  label: string;
  kind: MetricKind;
  direction: Direction;
}

export const COMPARE_METRICS: MetricSpec[] = [
  { key: "net_pnl", label: "Net P&L", kind: "money", direction: "higher" },
  { key: "net_return", label: "Net return", kind: "percent", direction: "higher" },
  { key: "final_equity", label: "Final equity", kind: "money", direction: "higher" },
  { key: "max_drawdown", label: "Max drawdown", kind: "percent", direction: "lower" },
  { key: "win_rate", label: "Win rate", kind: "percent", direction: "higher" },
  { key: "profit_factor", label: "Profit factor", kind: "ratio", direction: "higher" },
  { key: "expectancy", label: "Expectancy", kind: "money", direction: "higher" },
  { key: "sharpe_like", label: "Sharpe-like", kind: "ratio", direction: "higher" },
  { key: "total_costs", label: "Total costs", kind: "money", direction: "lower" },
  { key: "number_of_trades", label: "Trades", kind: "count", direction: "none" },
];

export const MIN_COMPARE = 2;
export const MAX_COMPARE = 3;

const cleanDecimal = (value: string | number | null | undefined): string | null => {
  if (value == null) return null;
  const text = String(value).trim();
  return /^[+-]?\d+(\.\d+)?$/.test(text) ? text : null;
};

const negate = (value: string): string => (value.startsWith("-") ? value.slice(1) : "-" + value.replace(/^\+/, ""));

/** b minus a as an exact decimal string; null when either side is missing or not a decimal. */
export function decimalDifference(a: string | number | null | undefined, b: string | number | null | undefined): string | null {
  const left = cleanDecimal(a);
  const right = cleanDecimal(b);
  return left === null || right === null ? null : sumDecimalStrings([right, negate(left)]);
}

export function formatMetric(kind: MetricKind, value: string | number | null | undefined): string {
  const text = cleanDecimal(value);
  if (text === null) return "--";
  if (kind === "money") return formatMoney(text);
  if (kind === "percent") return formatPercent(text);
  if (kind === "ratio") return formatMoney(text, 2);
  return formatMoney(text, 0);
}

export interface MetricCell {
  text: string;
  /** Difference from the first run, as text; empty for the first run itself or when not comparable. */
  delta: string;
  /** True when this run has the best value of the row (never set when direction is "none" or all tie). */
  best: boolean;
}

export interface MetricRow {
  spec: MetricSpec;
  cells: MetricCell[];
}

/** One row per metric, one cell per run, in the order the runs are given. */
export function metricRows(runs: BacktestRun[]): MetricRow[] {
  return COMPARE_METRICS.map((spec) => {
    const values = runs.map((run) => cleanDecimal(run.metrics?.[spec.key]));
    let bestIndex = -1;
    if (spec.direction !== "none") {
      values.forEach((value, index) => {
        if (value === null) return;
        if (bestIndex < 0) { bestIndex = index; return; }
        const order = compareDecimals(value, values[bestIndex] as string);
        if (order !== null && (spec.direction === "higher" ? order > 0 : order < 0)) bestIndex = index;
      });
      const everyEqual = values.every((value) => value !== null && compareDecimals(value, values[0] as string) === 0);
      if (everyEqual) bestIndex = -1;
    }
    const cells = values.map((value, index) => {
      const diff = index === 0 ? null : decimalDifference(values[0], value);
      let delta = "";
      if (diff !== null) {
        const shown = spec.kind === "percent" ? formatPercent(diff) : formatMetric(spec.kind === "count" ? "count" : "money", diff);
        const sign = compareDecimals(diff, "0");
        delta = sign === 1 ? `+${shown}` : shown;
      }
      return { text: formatMetric(spec.kind, values[index]), delta, best: index === bestIndex };
    });
    return { spec, cells };
  });
}

export interface ConfigRow {
  label: string;
  values: string[];
  same: boolean;
}

const text = (value: unknown): string => (value == null || value === "" ? "--" : typeof value === "object" ? JSON.stringify(value) : String(value));

/** What went into each run, side by side, so a difference in results can be traced to a difference in set-up. */
export function configRows(runs: BacktestRun[], names: { version: (run: BacktestRun) => string; instrument: (run: BacktestRun) => string }): ConfigRow[] {
  const cost = (run: BacktestRun) => {
    const model = run.cost_model as unknown as Record<string, unknown> | null;
    return model ? `${text(model.model_id)} (rates ${text(model.rates_as_of)}, ${text(model.rates_status)})` : "--";
  };
  const config = (run: BacktestRun, key: string) => text((run.config as Record<string, unknown> | null)?.[key]);
  const raw: [string, (run: BacktestRun) => string][] = [
    ["Strategy version", names.version],
    ["Instrument", names.instrument],
    ["Timeframe", (run) => run.timeframe],
    ["From", (run) => run.from_ts],
    ["To", (run) => run.to_ts],
    ["Starting capital", (run) => config(run, "initial_capital")],
    ["Slippage (bps)", (run) => config(run, "slippage_bps")],
    ["Cost model", cost],
    ["Premiums", (run) => text(run.premium_source)],
    ["Bars used", (run) => text(run.data_snapshot?.bars_in_range)],
    ["Data fingerprint", (run) => text(run.data_snapshot?.candles_sha256)],
    ["Result fingerprint", (run) => text(run.result_sha256)],
  ];
  return raw.map(([label, read]) => {
    const values = runs.map(read);
    return { label, values, same: values.every((value) => value === values[0]) };
  });
}

/** The set-up rows that differ between the runs (the result fingerprint is expected to differ, so it is left out). */
export function differingInputs(rows: ConfigRow[]): string[] {
  return rows.filter((row) => !row.same && row.label !== "Result fingerprint").map((row) => row.label);
}
