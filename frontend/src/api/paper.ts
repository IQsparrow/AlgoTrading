import { apiRequest } from "./client";
import type {
  DailySummary,
  InstrumentDisplay,
  PaperAccount,
  PaperAccountView,
  PaperDeployment,
  PaperLedgerRow,
  PaperOrder,
  PaperOrderDetail,
  PaperRiskEvent,
  PaperSignal,
  PaperStepResult,
  ReconcileReport,
} from "./types";

const BASE = "/api/v1/paper";

export interface DeploymentRequest {
  account_id: string;
  strategy_version_id: string;
  instrument_id: string;
  from_ts: string;
  slippage_bps: string;
  contract_mode?: string;
  lots?: number;
  mode?: string;
  signal_source?: "rules" | "external";
}

export function listAccounts(): Promise<PaperAccount[]> {
  return apiRequest<PaperAccount[]>(`${BASE}/accounts`);
}

export function createAccount(name: string, capital: string): Promise<PaperAccount> {
  return apiRequest<PaperAccount>(`${BASE}/accounts`, {
    method: "POST",
    body: JSON.stringify({ name, capital }),
  });
}

export function getAccount(accountId: string): Promise<PaperAccountView> {
  return apiRequest<PaperAccountView>(`${BASE}/accounts/${accountId}`);
}

export function setKillSwitch(accountId: string, enabled: boolean): Promise<{ kill_switch: boolean }> {
  return apiRequest<{ kill_switch: boolean }>(`${BASE}/accounts/${accountId}/kill-switch`, {
    method: "POST",
    body: JSON.stringify({ enabled }),
  });
}

export interface RiskProfileUpdate {
  expected_version: number;
  max_order_qty: number;
  max_notional: string;
  max_open_positions: number;
  max_trade_loss?: string;
  max_daily_loss?: string;
}

export function updateRiskProfile(accountId: string, body: RiskProfileUpdate): Promise<unknown> {
  return apiRequest<unknown>(`${BASE}/accounts/${accountId}/risk-profile`, {
    method: "PATCH",
    body: JSON.stringify(body),
  });
}

export function getReconciliation(accountId: string): Promise<ReconcileReport> {
  return apiRequest<ReconcileReport>(`${BASE}/accounts/${accountId}/reconciliation`);
}

export function getLedger(accountId: string): Promise<PaperLedgerRow[]> {
  return apiRequest<PaperLedgerRow[]>(`${BASE}/accounts/${accountId}/ledger`);
}

export function getOrders(accountId: string): Promise<PaperOrder[]> {
  return apiRequest<PaperOrder[]>(`${BASE}/accounts/${accountId}/orders`);
}

export function getRiskEvents(accountId: string): Promise<PaperRiskEvent[]> {
  return apiRequest<PaperRiskEvent[]>(`${BASE}/accounts/${accountId}/risk-events`);
}

export function getDeploymentSignals(deploymentId: string): Promise<{ items: PaperSignal[] }> {
  return apiRequest(`${BASE}/deployments/${deploymentId}/signals`);
}

export function listDeployments(accountId: string): Promise<PaperDeployment[]> {
  return apiRequest<PaperDeployment[]>(`${BASE}/accounts/${accountId}/deployments`);
}

export function createDeployment(body: DeploymentRequest): Promise<PaperDeployment> {
  return apiRequest<PaperDeployment>(`${BASE}/deployments`, {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function setDeploymentEnabled(deploymentId: string, enabled: boolean): Promise<PaperDeployment> {
  return apiRequest<PaperDeployment>(`${BASE}/deployments/${deploymentId}`, {
    method: "PATCH",
    body: JSON.stringify({ enabled }),
  });
}

/** Processes the bars that are now available after the saved cursor. Manual trigger; no background worker yet. */
export function stepDeployment(deploymentId: string): Promise<PaperStepResult> {
  return apiRequest<PaperStepResult>(`${BASE}/deployments/${deploymentId}/step`, { method: "POST" });
}

export function getOrderDetail(orderId: string): Promise<PaperOrderDetail> {
  return apiRequest<PaperOrderDetail>(`${BASE}/orders/${orderId}`);
}

/** Per account for one IST day: trades, P&L, costs, drawdown, risk events and data gaps. */
export function getDailySummary(day: string, mode: string): Promise<DailySummary> {
  const query = new URLSearchParams({ day, mode });
  return apiRequest<DailySummary>(`${BASE}/summary?${query.toString()}`);
}

export type SignalAction = "ENTER_LONG" | "ENTER_SHORT" | "EXIT";

/** The token is shown once: it is never returned again and must not be stored in the browser. */
export interface SignalToken {
  token: string;
  webhook_path: string;
  body_example: Record<string, string>;
}

export function submitSignal(deploymentId: string, body: { action: SignalAction; note?: string; at?: string }): Promise<PaperSignal> {
  return apiRequest(`${BASE}/deployments/${deploymentId}/signals`, { method: "POST", body: JSON.stringify(body) });
}

/** Creates the token the first time and rotates it after; the old token stops working. */
export function rotateSignalToken(deploymentId: string): Promise<SignalToken> {
  return apiRequest(`${BASE}/deployments/${deploymentId}/signal-token`, { method: "POST" });
}

export function revokeSignalToken(deploymentId: string): Promise<null> {
  return apiRequest(`${BASE}/deployments/${deploymentId}/signal-token`, { method: "DELETE" });
}

/** GET /paper/accounts/{id}/trades (D103). Money is a string. */
export interface ClosedTrade {
  id: string;
  instrument_id: string;
  instrument: InstrumentDisplay | null;
  deployment_id: string | null;
  direction: "LONG" | "SHORT";
  qty: number;
  entry_order_id: string;
  entry_ts: string;
  entry_price: string;
  exit_order_id: string;
  exit_ts: string;
  exit_price: string;
  exit_day_ist: string;
  gross: string;
  costs: string;
  net: string;
  exit_reason: string;
}

export interface OpenLot {
  instrument_id: string;
  instrument: InstrumentDisplay | null;
  deployment_id: string | null;
  direction: "LONG" | "SHORT";
  qty: number;
  entry_ts: string;
  entry_price: string;
}

export interface TradesPage {
  items: ClosedTrade[];
  total: number;
  truncated: boolean;
  open: OpenLot[];
}

/** `from` is inclusive and `to` exclusive, both on the exit time. */
export function getTrades(accountId: string, range: { from?: string; to?: string; limit?: number } = {}): Promise<TradesPage> {
  const query = new URLSearchParams();
  if (range.from) query.set("from", range.from);
  if (range.to) query.set("to", range.to);
  if (range.limit) query.set("limit", String(range.limit));
  const text = query.toString();
  const suffix = text === "" ? "" : `?${text}`;
  return apiRequest(`${BASE}/accounts/${accountId}/trades${suffix}`);
}
