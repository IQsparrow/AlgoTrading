// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as paper from "../api/paper";
import { ApiError } from "../api/client";
import { listStrategies, listVersions } from "../api/strategies";
import type { PaperDeployment, PaperSignal } from "../api/types";
import { SignalsScreen } from "./SignalsScreen";

vi.mock("../api/paper", () => ({ listAccounts: vi.fn(), listDeployments: vi.fn(), getDeploymentSignals: vi.fn(), submitSignal: vi.fn(), rotateSignalToken: vi.fn(), revokeSignalToken: vi.fn() }));
vi.mock("../api/strategies", () => ({ listStrategies: vi.fn(), listVersions: vi.fn() }));

const base: Omit<PaperDeployment, "id" | "instrument"> = { account_id: "a1", strategy_version_id: "v1", instrument_id: "i1", mode: "paper", timeframe: "5m", from_ts: "", slippage_bps: "5", cost_model_id: "x", enabled: true,
  cursor_ts: null, pending: null, has_position: false, data_halt_ts: null, blocked_days: [], realized_by_day: {}, created_at: "" };
const external: PaperDeployment = { ...base, id: "d1", instrument: { symbol: "NIFTY 50", segment: "IDX", expiry: null, strike: null, option_type: null }, signal_source: "external", signal_webhook_enabled: false };
const rules: PaperDeployment = { ...base, id: "d2", instrument: { symbol: "RELIANCE", segment: "EQ", expiry: null, strike: null, option_type: null }, signal_source: "rules" };
const signal = (id: string, status: PaperSignal["status"], reason = ""): PaperSignal => ({ id, deployment_id: "d1", source: "manual", action: "ENTER_LONG", received_at: "2026-11-27T04:00:00Z", status, status_reason: reason, bar_ts: null, note: "n" + id });

const btn = (name: string) => screen.getByRole("button", { name }) as HTMLButtonElement;

beforeEach(() => {
  vi.mocked(paper.listAccounts).mockResolvedValue([{ id: "a1", name: "Main paper", mode: "paper", base_currency: "INR", capital: "100000", created_at: "" }]);
  vi.mocked(paper.listDeployments).mockResolvedValue([external, rules]);
  vi.mocked(paper.getDeploymentSignals).mockResolvedValue({ items: [signal("s1", "CONSUMED"), signal("s2", "IGNORED", "no bar")] });
  vi.mocked(listStrategies).mockResolvedValue([{ id: "s1", name: "Manual and outside signals", description: "", created_at: "" }]);
  vi.mocked(listVersions).mockResolvedValue([{ id: "v1", strategy_id: "s1", version_int: 2, dsl_schema_version: "1.3", validated: true, created_at: "", dsl_json: {} } as never]);
  Object.assign(navigator, { clipboard: { writeText: vi.fn().mockResolvedValue(undefined) } });
  window.localStorage.clear();
});
afterEach(() => { cleanup(); vi.resetAllMocks(); });

describe("Signals", () => {
  it("offers only outside-signal deployments by name, with the timing note and the signals table", async () => {
    render(<SignalsScreen />);
    const picker = await screen.findByLabelText("Deployment");
    const options = within(picker).getAllByRole("option").map((o) => o.textContent);
    expect(options).toEqual(["Main paper · NIFTY 50 · Manual and outside signals v2 · Paper"]);
    expect(screen.getByText("A signal is decided when the current bar closes and fills at the next bar's open.")).toBeTruthy();
    expect(screen.getByText("PAPER")).toBeTruthy();
    const table = await screen.findByRole("region", { name: "Outside signals" });
    expect(await within(table).findByText("CONSUMED")).toBeTruthy();
    expect(within(table).getByText("no bar")).toBeTruthy();
  });

  it("asks before sending, sends nothing on Cancel, and posts the action and note on confirm", async () => {
    vi.mocked(paper.submitSignal).mockResolvedValue(signal("s3", "PENDING"));
    render(<SignalsScreen />);
    await screen.findByLabelText("Deployment");
    fireEvent.change(screen.getByLabelText("Note (optional)"), { target: { value: " breakout " } });
    fireEvent.click(btn("Enter long"));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText("Enter long on NIFTY 50?")).toBeTruthy();
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(paper.submitSignal).not.toHaveBeenCalled();
    fireEvent.click(btn("Enter long"));
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Send signal" }));
    await waitFor(() => expect(paper.submitSignal).toHaveBeenCalledWith("d1", { action: "ENTER_LONG", note: "breakout" }));
    expect(await screen.findByText("Signal sent.")).toBeTruthy();
    await waitFor(() => expect(vi.mocked(paper.getDeploymentSignals).mock.calls.length).toBeGreaterThan(1));
  });

  it("sends an optional IST signal time as an aware timestamp and blocks a malformed one", async () => {
    vi.mocked(paper.submitSignal).mockResolvedValue(signal("s3", "PENDING"));
    render(<SignalsScreen />);
    await screen.findByLabelText("Deployment");
    fireEvent.change(screen.getByLabelText("Signal time (IST, optional)"), { target: { value: "2026-11-25T10:05" } });
    fireEvent.click(btn("Exit"));
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Send signal" }));
    await waitFor(() => expect(paper.submitSignal).toHaveBeenCalledWith("d1", { action: "EXIT", at: "2026-11-25T10:05:00+05:30" }));
    await waitFor(() => expect((screen.getByLabelText("Signal time (IST, optional)") as HTMLInputElement).value).toBe(""));
  });

  it("shows the waiting note under a waiting signal and right after sending one", async () => {
    const waiting = { ...signal("s9", "PENDING"), waiting_for_bars: true, waiting_note: "Waiting for bars after 27 Nov, 15:20 IST.", last_bar_ts: "2026-11-27T09:50:00Z" };
    vi.mocked(paper.getDeploymentSignals).mockResolvedValue({ items: [waiting, signal("s1", "CONSUMED")] });
    vi.mocked(paper.submitSignal).mockResolvedValue(waiting);
    render(<SignalsScreen />);
    const table = await screen.findByRole("region", { name: "Outside signals" });
    expect(within(table).getAllByText("Waiting for bars after 27 Nov, 15:20 IST.")).toHaveLength(1);
    fireEvent.click(btn("Enter long"));
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Send signal" }));
    expect(await screen.findByText("Sent. Waiting for bars after 27 Nov, 15:20 IST.")).toBeTruthy();
  });

  it("says nothing extra for a signal that is not waiting", async () => {
    vi.mocked(paper.submitSignal).mockResolvedValue(signal("s3", "PENDING"));
    render(<SignalsScreen />);
    await screen.findByLabelText("Deployment");
    fireEvent.click(btn("Exit"));
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Send signal" }));
    await screen.findByText("Signal sent.");
    expect(screen.queryByText(/^Sent\./)).toBeNull();
  });

  it("warns that an index may be too big for a small account, and not for equities", async () => {
    render(<SignalsScreen />);
    expect(await screen.findByText(/This is an index\. One lot can cost more than a small account holds/)).toBeTruthy();
    cleanup();
    vi.mocked(paper.listDeployments).mockResolvedValue([{ ...external, instrument: { symbol: "RELIANCE", segment: "EQ", expiry: null, strike: null, option_type: null } }]);
    render(<SignalsScreen />);
    await screen.findByLabelText("Deployment");
    expect(screen.queryByText(/This is an index/)).toBeNull();
  });

  it("shows a server refusal such as the signal limit", async () => {
    vi.mocked(paper.submitSignal).mockRejectedValue(new ApiError(429, "TOO_MANY_SIGNALS", "Too many signals, slow down"));
    render(<SignalsScreen />);
    await screen.findByLabelText("Deployment");
    fireEvent.click(btn("Exit"));
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Send signal" }));
    expect(await screen.findByText("Too many signals, slow down")).toBeTruthy();
  });

  it("shows a new token once with the copy warning, never stores it, and revokes after a confirm", async () => {
    vi.mocked(paper.rotateSignalToken).mockResolvedValue({ token: "tok-SECRET-1234567890abcdef", webhook_path: "/api/v1/signals/webhook", body_example: { token: "tok-SECRET-1234567890abcdef", action: "ENTER_LONG", note: "optional" } });
    vi.mocked(paper.revokeSignalToken).mockResolvedValue(null);
    render(<SignalsScreen />);
    await screen.findByLabelText("Deployment");
    expect(screen.getByText("No token")).toBeTruthy();
    expect(btn("Revoke token").disabled).toBe(true);
    fireEvent.click(btn("Create token"));
    const box = await screen.findByRole("group", { name: "New webhook token" });
    expect(within(box).getByText("Copy it now; it is not shown again.")).toBeTruthy();
    expect(within(box).getByText("tok-SECRET-1234567890abcdef")).toBeTruthy();
    expect(within(box).getByText(/\/api\/v1\/signals\/webhook$/)).toBeTruthy();
    expect(JSON.stringify({ ...window.localStorage })).not.toContain("SECRET");
    fireEvent.click(within(box).getByRole("button", { name: "Copy body" }));
    await waitFor(() => expect(navigator.clipboard.writeText).toHaveBeenCalledWith(expect.stringContaining('"action": "ENTER_LONG"')));
    fireEvent.click(within(box).getByRole("button", { name: "Done, I copied it" }));
    expect(screen.queryByText("tok-SECRET-1234567890abcdef")).toBeNull();
    expect(screen.getByText("Token active")).toBeTruthy();
    expect(btn("Rotate token")).toBeTruthy();
    fireEvent.click(btn("Revoke token"));
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Revoke" }));
    await waitFor(() => expect(paper.revokeSignalToken).toHaveBeenCalledWith("d1"));
    expect(await screen.findByText("No token")).toBeTruthy();
  });

  it("shows an empty state with a way to Deployments, and an error with Retry", async () => {
    const open = vi.fn();
    vi.mocked(paper.listDeployments).mockResolvedValue([rules]);
    render(<SignalsScreen onOpen={open} />);
    fireEvent.click(await screen.findByRole("button", { name: "Open Deployments" }));
    expect(open).toHaveBeenCalledWith("deployments");
    cleanup();
    vi.mocked(paper.listAccounts).mockRejectedValueOnce(new Error("accounts down"));
    vi.mocked(paper.listDeployments).mockResolvedValue([external]);
    render(<SignalsScreen />);
    expect(await screen.findByText("accounts down")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByLabelText("Deployment")).toBeTruthy();
  });

  it("shows a signals error with Retry inside the table", async () => {
    vi.mocked(paper.getDeploymentSignals).mockRejectedValueOnce(new Error("signals down"));
    render(<SignalsScreen />);
    expect(await screen.findByText("signals down")).toBeTruthy();
    fireEvent.click(within(screen.getByRole("region", { name: "Outside signals" })).getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("CONSUMED")).toBeTruthy();
  });
});
