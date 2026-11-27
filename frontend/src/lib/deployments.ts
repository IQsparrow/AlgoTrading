import { ApiError } from "../api/client";
import type { DeploymentRequest } from "../api/paper";
import type { PaperDeployment } from "../api/types";
import { sumDecimalStrings } from "./format";
import { sessionStartIso, validateSlippage, type Result } from "./paper";

export function istDay(now: Date): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata", year: "numeric", month: "2-digit", day: "2-digit" }).format(now);
}

export function dayRealized(deployments: PaperDeployment[], day: string): string | null {
  return sumDecimalStrings(deployments.map((deployment) => deployment.realized_by_day[day] ?? "0"));
}

export const DUPLICATE_DEPLOYMENT_TEXT = "This account already runs a deployment on this instrument";

/** The id of the deployment a refused duplicate collides with, or null for any other error. */
export function duplicateDeploymentId(error: unknown): string | null {
  if (!(error instanceof ApiError) || error.code !== "DUPLICATE_DEPLOYMENT") return null;
  const id = (error.details as { deployment_id?: unknown } | null | undefined)?.deployment_id;
  return typeof id === "string" && id !== "" ? id : null;
}

export function signalSourceLabel(source: PaperDeployment["signal_source"]): string {
  return source === "external" ? "Outside signals" : "Rules";
}

interface Draft {
  accountId: string; versionId: string; instrumentId: string; date: string; slippage: string;
  contractMode: string; mode: "paper" | "paper-live"; lots: string; signalSource: "rules" | "external";
}

export function deploymentPayload(draft: Draft): Result<DeploymentRequest> {
  if (!draft.accountId || !draft.versionId || !draft.instrumentId) {
    return { ok: false, error: "Select an account, strategy version and instrument first." };
  }
  const start = sessionStartIso(draft.date);
  if (!start.ok) return start;
  const slippageError = validateSlippage(draft.slippage);
  if (slippageError) return { ok: false, error: slippageError };
  const lots = Number(draft.lots);
  if (draft.lots.trim() && (!/^\d+$/.test(draft.lots.trim()) || !Number.isSafeInteger(lots) || lots < 1)) {
    return { ok: false, error: "Lots must be a positive whole number." };
  }
  return { ok: true, value: {
    account_id: draft.accountId, strategy_version_id: draft.versionId, instrument_id: draft.instrumentId,
    from_ts: start.value, slippage_bps: draft.slippage.trim(), contract_mode: draft.contractMode,
    mode: draft.mode, signal_source: draft.signalSource, ...(draft.lots.trim() ? { lots } : {}),
  } };
}