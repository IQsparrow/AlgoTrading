// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { PaperPanel } from "./PaperPanel";
import * as paper from "../api/paper";
import { ApiError, apiRequest } from "../api/client";
import { listStrategies, listVersions } from "../api/strategies";
import type { PaperAccountView, PaperDeployment } from "../api/types";

vi.mock("../api/client", async (original) => ({ ...(await original<typeof import("../api/client")>()), apiRequest: vi.fn(), errorMessage: (error: Error) => error.message }));
vi.mock("../api/strategies", () => ({ listStrategies: vi.fn(), listVersions: vi.fn() }));
vi.mock("../api/paper", () => ({ createAccount: vi.fn(), createDeployment: vi.fn(), getAccount: vi.fn(), getLedger: vi.fn(), getOrderDetail: vi.fn(),
  getOrders: vi.fn(), getReconciliation: vi.fn(), getRiskEvents: vi.fn(), listAccounts: vi.fn(), listDeployments: vi.fn(),
  setDeploymentEnabled: vi.fn(), setKillSwitch: vi.fn(), stepDeployment: vi.fn(), updateRiskProfile: vi.fn(), getDeploymentSignals: vi.fn() }));

const view: PaperAccountView = { id: "a1", name: "Main paper", mode: "paper", base_currency: "INR", capital: "100000", cash: "99912.34",
  equity: "100022.34", realized_pnl: "12.34", kill_switch: false, created_at: "2026-11-27T04:00:00Z",
  risk_profile: { max_order_qty: 10, max_notional: "1000000", max_open_positions: 3, max_daily_loss: "5000", max_trade_loss: "0", version: 1 },
  positions: [{ instrument_id: "i1", instrument: { symbol: "RELIANCE", segment: "EQ", expiry: null, strike: null, option_type: null },
    net_qty: 10, avg_price: "10.00", mark_price: "11.00", market_value: "110.00", blocked_margin: "0", unrealized_pnl: "10", realized_pnl: "12.34" }] };
const deployment: PaperDeployment = { id: "d1", account_id: "a1", strategy_version_id: "v1", instrument_id: "i1", instrument: view.positions[0].instrument,
  mode: "paper", timeframe: "1m", from_ts: "2026-11-27T03:45:00Z", slippage_bps: "5", cost_model_id: "in_equity_intraday_v1", enabled: true,
  cursor_ts: "2026-11-27T04:00:00Z", pending: null, has_position: true, data_halt_ts: null, blocked_days: [], realized_by_day: { "2026-11-27": "12.34" },
  created_at: "2026-11-27T03:45:00Z", signal_source: "external" };

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] }); vi.setSystemTime(new Date("2026-11-27T05:00:00Z"));
  vi.mocked(paper.listAccounts).mockResolvedValue([{ id: "a1", name: "Main paper", mode: "paper", base_currency: "INR", capital: "100000", created_at: "" }]);
  vi.mocked(apiRequest).mockResolvedValue([{ id: "i1", symbol: "RELIANCE", name: "Reliance", segment: "EQ", data_source: "synthetic" }]);
  vi.mocked(listStrategies).mockResolvedValue([{ id: "s1", name: "Manual and outside signals", description: "", created_at: "" }]);
  vi.mocked(listVersions).mockResolvedValue([{ id: "v1", version_int: 1 }] as Awaited<ReturnType<typeof listVersions>>);
  vi.mocked(paper.getAccount).mockResolvedValue(view);
  vi.mocked(paper.listDeployments).mockResolvedValue([deployment]);
  vi.mocked(paper.getReconciliation).mockResolvedValue({ status: "OK", checks: [], positions: [], cash: { ledger: view.cash, expected: view.cash } });
  vi.mocked(paper.getOrders).mockResolvedValue([]); vi.mocked(paper.getLedger).mockResolvedValue([]); vi.mocked(paper.getRiskEvents).mockResolvedValue([]);
  vi.mocked(paper.getDeploymentSignals).mockResolvedValue({ items: [{ id: "sig1", deployment_id: "d1", source: "manual", action: "ENTER_LONG", received_at: "2026-11-27T04:00:00Z", status: "CONSUMED", status_reason: "Filled next open", bar_ts: "2026-11-27T04:00:00Z", note: "" }] });
  vi.mocked(paper.createDeployment).mockResolvedValue(deployment);
  vi.mocked(paper.stepDeployment).mockResolvedValue({ deployment_id: "d1", bars_available: 1, bars_used: 1, processed: 1, cursor_ts: deployment.cursor_ts, filled: 0, rejected: 0, blocked: 0, order_ids: [], data_halted_at: null, cash: view.cash });
});
afterEach(() => { cleanup(); vi.useRealTimers(); vi.resetAllMocks(); });

async function loaded() { await waitFor(() => expect(within(screen.getByRole("region", { name: "Cash" })).getByText("99,912.34")).toBeTruthy()); }

describe("Deployments workspace", () => {
  it("shows the limits in use read-only with a link to Settings, and no editor or kill button", async () => {
    const open = vi.fn();
    render(<PaperPanel role="owner" onOpenRisk={open} />); await loaded();
    expect(screen.getByText("Risk limits in use")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Account kill switch/ })).toBeNull();
    expect(screen.queryByRole("button", { name: "Save limits" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /Change in Settings/ }));
    expect(open).toHaveBeenCalled();
  });
  it("shows four account KPIs, mode/source/state labels, and all five tabs", async () => {
    render(<PaperPanel role="owner" />); await loaded();
    expect(screen.getByRole("region", { name: "Day P&L" }).textContent).toContain("+12.34");
    expect(screen.getByText("Running")).toBeTruthy(); expect(screen.getByText("Outside signals")).toBeTruthy();
    expect(screen.getAllByRole("tab").map((tab) => tab.textContent)).toEqual(["Positions", "Orders", "Ledger", "Risk events", "Signals"]);
    fireEvent.click(screen.getByRole("tab", { name: "Orders" })); expect(screen.getByText("No orders yet.")).toBeTruthy();
    fireEvent.click(screen.getByRole("tab", { name: "Ledger" })); expect(screen.getByText("No ledger entries.")).toBeTruthy();
    fireEvent.click(screen.getByRole("tab", { name: "Risk events" })); expect(screen.getByText("No risk events.")).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Selected deployment"), { target: { value: "d1" } });
    fireEvent.click(screen.getByRole("tab", { name: "Signals" })); expect(await screen.findByText("Consumed")).toBeTruthy();
    expect(paper.getDeploymentSignals).toHaveBeenCalledWith("d1");
  });
  it("marks a version with partial exits or option legs backtest only, and does not offer it first", async () => {
    vi.mocked(listVersions).mockResolvedValue([
      { id: "v2", version_int: 2, dsl_json: { risk: { partial_exits: { steps: [] } } } },
      { id: "v1", version_int: 1, dsl_json: { risk: {} } },
    ] as unknown as Awaited<ReturnType<typeof listVersions>>);
    render(<PaperPanel role="owner" />); await loaded(); fireEvent.click(screen.getByRole("button", { name: "New deployment" }));
    const select = within(screen.getByRole("dialog")).getByLabelText("Strategy version") as HTMLSelectElement;
    const only = within(select).getByRole("option", { name: /v2 — backtest only/ }) as HTMLOptionElement;
    expect(only.disabled).toBe(true);
    expect(select.value).toBe("v1");
  });
  it("shows the BACKTEST_ONLY_FEATURE refusal in plain words when the API refuses a deployment", async () => {
    vi.mocked(paper.createDeployment).mockRejectedValue(new ApiError(422, "BACKTEST_ONLY_FEATURE", "this strategy uses multi-leg options, which run in the Indian backtest only; paper trading does not support them yet (docs/28)", { features: ["multi-leg options"] }));
    render(<PaperPanel role="owner" />); await loaded(); fireEvent.click(screen.getByRole("button", { name: "New deployment" }));
    const drawer = screen.getByRole("dialog");
    fireEvent.change(within(drawer).getByLabelText("Start date"), { target: { value: "2026-11-27" } });
    fireEvent.click(within(drawer).getByRole("button", { name: "Review" })); fireEvent.click(within(drawer).getByRole("button", { name: "Deploy strategy" }));
    const text = await screen.findByText(/^Backtest only: this strategy uses multi-leg options/);
    expect(text.textContent).toContain("Used here: multi-leg options.");
    expect(text.textContent).toContain("Run it from Backtests instead.");
  });
  it("creates an outside-signal paper deployment with account and decimal-string values", async () => {
    render(<PaperPanel role="owner" />); await loaded(); fireEvent.click(screen.getByRole("button", { name: "New deployment" }));
    const drawer = screen.getByRole("dialog"); expect(within(drawer).getByLabelText("Deployment account")).toBeTruthy();
    fireEvent.change(within(drawer).getByLabelText("Signals come from"), { target: { value: "external" } });
    expect(within(drawer).getByText(/Its timeframe, session, sizing, stop and target still apply/)).toBeTruthy();
    fireEvent.change(within(drawer).getByLabelText("Start date"), { target: { value: "2026-11-27" } });
    fireEvent.change(within(drawer).getByLabelText("Lots"), { target: { value: "2" } });
    fireEvent.click(within(drawer).getByRole("button", { name: "Review" })); fireEvent.click(within(drawer).getByRole("button", { name: "Deploy strategy" }));
    await screen.findByText("Deployment created. Step it to process bars.");
    expect(paper.createDeployment).toHaveBeenCalledWith({ account_id: "a1", strategy_version_id: "v1", instrument_id: "i1", from_ts: "2026-11-27T09:15:00+05:30", slippage_bps: "5", contract_mode: "specific", mode: "paper", signal_source: "external", lots: 2 });
  });
  it("explains a duplicate deployment and links to the one that exists", async () => {
    vi.mocked(paper.createDeployment).mockRejectedValue(new ApiError(422, "DUPLICATE_DEPLOYMENT", "this account already has a deployment on this instrument", { deployment_id: "d1" }));
    render(<PaperPanel role="owner" />); await loaded(); fireEvent.click(screen.getByRole("button", { name: "New deployment" }));
    const drawer = screen.getByRole("dialog");
    fireEvent.change(within(drawer).getByLabelText("Start date"), { target: { value: "2026-11-27" } });
    fireEvent.click(within(drawer).getByRole("button", { name: "Review" })); fireEvent.click(within(drawer).getByRole("button", { name: "Deploy strategy" }));
    expect(await within(drawer).findByText("This account already runs a deployment on this instrument")).toBeTruthy();
    expect(screen.queryByText(/this account already has a deployment on this instrument/)).toBeNull();
    fireEvent.click(within(drawer).getByRole("button", { name: "Show that deployment" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect((screen.getByLabelText("Selected deployment") as HTMLSelectElement).value).toBe("d1");
    expect(screen.queryByText("This account already runs a deployment on this instrument")).toBeNull();
  });
  it("shows other create errors as they come, with no link", async () => {
    vi.mocked(paper.createDeployment).mockRejectedValue(new ApiError(422, "VALIDATION_ERROR", "bad start date"));
    render(<PaperPanel role="owner" />); await loaded(); fireEvent.click(screen.getByRole("button", { name: "New deployment" }));
    const drawer = screen.getByRole("dialog");
    fireEvent.change(within(drawer).getByLabelText("Start date"), { target: { value: "2026-11-27" } });
    fireEvent.click(within(drawer).getByRole("button", { name: "Review" })); fireEvent.click(within(drawer).getByRole("button", { name: "Deploy strategy" }));
    expect(await within(drawer).findByText("bad start date")).toBeTruthy();
    expect(within(drawer).queryByRole("button", { name: "Show that deployment" })).toBeNull();
  });
  it("requires confirmation for pause and preserves manual Step", async () => {
    render(<PaperPanel role="owner" />); await loaded(); fireEvent.click(screen.getByRole("button", { name: "Step" }));
    await screen.findAllByText(/1 bars processed/); expect(paper.stepDeployment).toHaveBeenCalledWith("d1");
    fireEvent.click(screen.getByRole("button", { name: "Pause" })); expect(paper.setDeploymentEnabled).not.toHaveBeenCalled();
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Confirm" }));
    await screen.findByText("Deployment paused."); expect(paper.setDeploymentEnabled).toHaveBeenCalledWith("d1", false);
  });
  it("disables live-paper Step, shows feed halts, and gates live creation for members", async () => {
    vi.mocked(paper.listDeployments).mockResolvedValue([{ ...deployment, mode: "paper-live" }]);
    const feed = { session: { connected: false, issued_at: null, expires_at: null }, feed: { stale: true, state: "TOKEN_EXPIRED", last_message_age_seconds: 14 } } as unknown as NonNullable<Parameters<typeof PaperPanel>[0]["feed"]>;
    render(<PaperPanel role="member" feed={feed} />); await loaded();
    expect(screen.getByText(/Not connected, log in \(Flattrade session expired, log in again\)/)).toBeTruthy();
    expect(screen.getByRole("button", { name: "Open Connections" })).toBeTruthy();
    expect((screen.getByRole("button", { name: "Step" }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText("Token expired. New entries are blocked.")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "New deployment" }));
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "How it runs" }));
    expect((within(screen.getByRole("dialog")).getByRole("option", { name: "Live paper (Owner only)" }) as HTMLOptionElement).disabled).toBe(true);
  });
  it("shows load errors with retry, loading skeletons and no-account state", async () => {
    vi.mocked(paper.listAccounts).mockRejectedValueOnce(new Error("Account service unavailable")).mockResolvedValue([]);
    render(<PaperPanel />); expect(screen.getAllByLabelText("Loading value")).toHaveLength(4);
    expect(await screen.findByText("Account service unavailable")).toBeTruthy(); fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("No paper accounts yet.")).toBeTruthy();
  });
  it("clears old account data while a new account is loading", async () => {
    vi.mocked(paper.listAccounts).mockResolvedValue([{ id: "a1", name: "Main", mode: "paper", base_currency: "INR", capital: "1", created_at: "" }, { id: "a2", name: "Second", mode: "paper", base_currency: "INR", capital: "1", created_at: "" }]);
    render(<PaperPanel />); await loaded();
    vi.mocked(paper.getAccount).mockImplementation(() => new Promise(() => {}));
    await act(async () => fireEvent.change(screen.getByLabelText("Paper account"), { target: { value: "a2" } }));
    expect(screen.queryByText("99,912.34")).toBeNull(); expect(screen.getAllByLabelText("Loading value")).toHaveLength(4);
  });
  it("preserves the three-second live account refresh", async () => {
    const interval = vi.spyOn(window, "setInterval");
    vi.mocked(paper.listDeployments).mockResolvedValue([{ ...deployment, mode: "paper-live" }]);
    render(<PaperPanel role="owner" />); await loaded();
    await waitFor(() => expect(interval).toHaveBeenCalledWith(expect.any(Function), 3000));
    const before = vi.mocked(paper.getAccount).mock.calls.length;
    const callback = interval.mock.calls.find((call) => call[1] === 3000)?.[0];
    await act(async () => { if (typeof callback === "function") await callback(); });
    expect(paper.getAccount).toHaveBeenCalledTimes(before + 1);
    interval.mockRestore();
  });
  it("retries a read-only Signals request without submitting a signal", async () => {
    vi.mocked(paper.getDeploymentSignals).mockRejectedValueOnce(new Error("Signals unavailable"));
    render(<PaperPanel />); await loaded();
    fireEvent.change(screen.getByLabelText("Selected deployment"), { target: { value: "d1" } });
    fireEvent.click(screen.getByRole("tab", { name: "Signals" }));
    expect(await screen.findByText("Signals unavailable")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("Consumed")).toBeTruthy();
    expect(paper.getDeploymentSignals).toHaveBeenCalledTimes(2);
  });
});