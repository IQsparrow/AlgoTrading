import type { PaperDeployment, PaperStepResult, ReconcileReport } from "../api/types";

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
