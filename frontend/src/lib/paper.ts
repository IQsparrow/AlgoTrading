import type {
  InstrumentDisplay,
  PaperDeployment,
  PaperStepResult,
  ReconcileReport,
} from "../api/types";

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** "31 Dec 2026" from an ISO date, without depending on the machine's locale. */
function expiryLabel(iso: string): string {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso);
  if (match === null) {
    return iso;
  }
  return `${Number(match[3])} ${MONTHS[Number(match[2]) - 1] ?? match[2]} ${match[1]}`;
}

/**
 * What a table shows for an instrument. An option reads as underlying, expiry, strike and CE or
 * PE; everything else shows its symbol. The ID is the last resort, when the server sent no name.
 */
export function describeInstrument(
  instrument: InstrumentDisplay | null | undefined,
  fallbackId: string,
): string {
  if (instrument === null || instrument === undefined) {
    return fallbackId;
  }
  if (instrument.segment !== "OPT" || instrument.strike === null || instrument.option_type === null) {
    return instrument.symbol;
  }
  const parts = instrument.symbol.split("-");
  const underlying = parts[0] ?? instrument.symbol;
  const expiry = instrument.expiry === null ? "" : `${expiryLabel(instrument.expiry)} `;
  return `${underlying} ${expiry}${instrument.strike} ${instrument.option_type}`;
}

/** Regular NSE session open in IST. Paper deployments start from this time on the chosen date. */
export const SESSION_START_IST = "09:15:00";
const IST_OFFSET = "+05:30";

/** Validation patterns mirror the API (AccountCreate.capital, DeploymentCreate.slippage_bps). */
const CAPITAL_PATTERN = /^\d{1,15}(\.\d{1,2})?$/;
const SLIPPAGE_PATTERN = /^\d{1,3}(\.\d{1,4})?$/;
const DATE_PATTERN = /^\d{4}-\d{2}-\d{2}$/;

export type Result<T> = { ok: true; value: T } | { ok: false; error: string };

export function validateCapital(value: string): string | null {
  return CAPITAL_PATTERN.test(value.trim()) ? null : "Capital must be a number with at most 2 decimals";
}

export interface RiskLimitsDraft {
  maxOrderQty: string;
  maxNotional: string;
  maxOpenPositions: string;
  maxTradeLoss?: string;
  maxDailyLoss?: string;
}

export interface RiskLimitsValue {
  max_order_qty: number;
  max_notional: string;
  max_open_positions: number;
  max_trade_loss?: string;
  max_daily_loss?: string;
}

export function riskAmountInput(value: string): string {
  const [whole, fraction] = value.split(".");
  const trimmed = fraction?.replace(/0+$/, "");
  return trimmed ? `${whole}.${trimmed}` : whole;
}

function validRiskAmount(value: string, positive: boolean): boolean {
  const text = value.trim();
  if (!/^\d+(\.\d{1,2})?$/.test(text) || text.length > 100) return false;
  const [whole, fraction = ""] = text.split(".");
  const cents = BigInt(whole + fraction.padEnd(2, "0"));
  return cents <= 100000000000000n && (!positive || cents > 0n);
}

/** Same bounds as the API (RiskProfileBody). */
export function validateRiskLimits(draft: RiskLimitsDraft): Result<RiskLimitsValue> {
  const qty = Number(draft.maxOrderQty);
  if (!/^\d+$/.test(draft.maxOrderQty.trim()) || qty < 1 || qty > 1_000_000) {
    return { ok: false, error: "Max order qty must be a whole number from 1 to 1000000" };
  }
  if (!validRiskAmount(draft.maxNotional, true)) {
    return { ok: false, error: "Max notional must be a positive amount with at most 2 decimals" };
  }
  const open = Number(draft.maxOpenPositions);
  if (!/^\d+$/.test(draft.maxOpenPositions.trim()) || open < 1 || open > 100) {
    return { ok: false, error: "Max open positions must be a whole number from 1 to 100" };
  }
  for (const [label, amount] of [["Max loss per trade", draft.maxTradeLoss], ["Max daily loss", draft.maxDailyLoss]]) {
    if (amount?.trim() && !validRiskAmount(amount, false)) {
      return { ok: false, error: `${label} must be a non-negative amount with at most 2 decimals` };
    }
  }
  return {
    ok: true,
    value: {
      max_order_qty: qty,
      max_notional: draft.maxNotional.trim(),
      max_open_positions: open,
      ...(draft.maxTradeLoss?.trim() ? { max_trade_loss: draft.maxTradeLoss.trim() } : {}),
      ...(draft.maxDailyLoss?.trim() ? { max_daily_loss: draft.maxDailyLoss.trim() } : {}),
    },
  };
}

export function validateSlippage(value: string): string | null {
  return SLIPPAGE_PATTERN.test(value.trim()) ? null : "Slippage must be a number in basis points";
}

/** IST session start for a `YYYY-MM-DD` date, as the API expects (timezone-aware). */
export function sessionStartIso(date: string): Result<string> {
  if (!DATE_PATTERN.test(date)) {
    return { ok: false, error: "Pick a start date" };
  }
  const parsed = new Date(`${date}T00:00:00Z`);
  if (Number.isNaN(parsed.getTime()) || parsed.toISOString().slice(0, 10) !== date) {
    return { ok: false, error: "Pick a valid start date" };
  }
  return { ok: true, value: `${date}T${SESSION_START_IST}${IST_OFFSET}` };
}

/** Short status for a deployment row. A pause overrides everything; a recorded data halt is shown as history. */
export function deploymentStatus(dep: PaperDeployment): string {
  if (!dep.enabled) {
    return "Paused";
  }
  if (dep.has_position) {
    return "In position";
  }
  if (dep.data_halt_ts !== null) {
    return "Data halt recorded";
  }
  return "Flat";
}

/** Sign tone for a decimal string, read from its text so no float arithmetic is involved. */
export function pnlTone(value: string): "up" | "down" | "flat" {
  const text = value.trim();
  if (text.startsWith("-")) {
    return "down";
  }
  return /[1-9]/.test(text) ? "up" : "flat";
}

export function reconcileLabel(report: ReconcileReport): { ok: boolean; text: string } {
  if (report.status === "OK") {
    return { ok: true, text: "Reconciled: positions and cash match executions" };
  }
  const failed = report.checks.filter((c) => !c.ok).map((c) => c.name);
  return { ok: false, text: `Mismatch: ${failed.join(", ")}` };
}

export function stepSummary(result: PaperStepResult): string {
  const halt = result.data_halted_at !== null ? " Data quality halt at the next bar." : "";
  return (
    `${result.processed} bars processed, ${result.filled} filled, ` +
    `${result.rejected} rejected, ${result.blocked} blocked.${halt}`
  );
}
