/** Pure helpers for the backtest panel. Money stays as strings; numbers are used only for chart coordinates. */

const DATE_RE = /^\d{4}-\d{2}-\d{2}$/;

/** IST is UTC+05:30 with no DST, so a fixed offset gives exact session bounds. */
const IST_OFFSET = "+05:30";

export type RangeResult =
  | { ok: true; from_ts: string; to_ts: string }
  | { ok: false; error: string };

/**
 * Converts inclusive IST calendar dates (YYYY-MM-DD) into the aware timestamps the API expects.
 * The `to` day is included through 23:59:59 IST.
 */
export function istRange(fromDate: string, toDate: string): RangeResult {
  if (!DATE_RE.test(fromDate) || !DATE_RE.test(toDate)) {
    return { ok: false, error: "Enter both dates as YYYY-MM-DD" };
  }
  if (Number.isNaN(Date.parse(fromDate)) || Number.isNaN(Date.parse(toDate))) {
    return { ok: false, error: "Enter valid calendar dates" };
  }
  if (fromDate > toDate) {
    return { ok: false, error: "From date must not be after To date" };
  }
  return {
    ok: true,
    from_ts: `${fromDate}T00:00:00${IST_OFFSET}`,
    to_ts: `${toDate}T23:59:59${IST_OFFSET}`,
  };
}

/** F&O runs (continuous, FUT, OPT, or an option selector) need in_fno_v1; the API refuses a mismatch. */
export function costModelFor(input: { contractMode: string; segment: string; hasOption: boolean }): string {
  const fno =
    input.contractMode === "continuous" ||
    input.segment === "FUT" ||
    input.segment === "OPT" ||
    input.hasOption;
  return fno ? "in_fno_v1" : "in_equity_intraday_v1";
}

/**
 * F&O runs price option legs from an assumed implied volatility (chain iv_source "assumed").
 * The note is shown only for the F&O cost model; equity runs get no note.
 */
export const IV_SOURCE_NOTE =
  "Option premiums use an assumed implied volatility (iv_source: assumed); candles are synthetic.";

export function ivNote(modelId: string): string | null {
  return modelId === "in_fno_v1" ? IV_SOURCE_NOTE : null;
}

/** Epoch seconds from an ISO timestamp, for chart and display helpers. */
export function epochSeconds(iso: string): number {
  return Math.floor(Date.parse(iso) / 1000);
}

/** Equity curve as chart points. Values are converted to numbers for drawing only. */
export function equitySeries(curve: { ts: string; equity: string }[]): { time: number; value: number }[] {
  return curve.map((p) => ({ time: epochSeconds(p.ts), value: Number(p.equity) }));
}

const COST_LABELS: [string, string][] = [
  ["brokerage", "Brokerage"],
  ["stt", "STT"],
  ["exchange_txn", "Exchange txn"],
  ["sebi_fee", "SEBI fee"],
  ["stamp_duty", "Stamp duty"],
  ["gst", "GST"],
  ["total", "Total"],
];

export interface CostRow {
  key: string;
  label: string;
  value: string;
}

/** Itemized cost rows in a fixed order, with the total last. */
export function costRows(costs: Record<string, string>): CostRow[] {
  return COST_LABELS.filter(([key]) => key in costs).map(([key, label]) => ({
    key,
    label,
    value: costs[key],
  }));
}

export const HEADLINE_METRICS: [string, string][] = [
  ["final_equity", "Final equity (includes open positions at mark)"],
  ["net_pnl", "Net P&L (realized)"],
  ["net_return", "Net return"],
  ["max_drawdown", "Max drawdown"],
  ["number_of_trades", "Trades"],
  ["win_rate", "Win rate"],
  ["profit_factor", "Profit factor"],
  ["total_costs", "Total costs"],
  ["sharpe_like", "Sharpe-like"],
  ["exposure", "Exposure"],
];

/** Null means "not defined for this run" (for example, no losing trades). */
export function formatMetric(value: string | number | null | undefined): string {
  if (value === null || value === undefined || value === "") {
    return "n/a";
  }
  return String(value);
}

export type ResultMatch = "IDENTICAL" | "DIFFERENT";

/** Compares a rerun's hash with the previous run. No previous run gives no comparison. */
export function resultMatch(previousHash: string | null, currentHash: string): ResultMatch | null {
  if (previousHash === null) {
    return null;
  }
  return previousHash === currentHash ? "IDENTICAL" : "DIFFERENT";
}
