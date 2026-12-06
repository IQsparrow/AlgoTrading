// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Mt5Approval } from "../../api/mt5";
import * as api from "../../api/mt5";
import { ApprovalBell } from "./ApprovalBell";

vi.mock("../../api/mt5", () => ({ listMt5Approvals: vi.fn(), approveMt5Order: vi.fn(), rejectMt5Order: vi.fn() }));

const approval = (over: Partial<Mt5Approval> = {}): Mt5Approval => ({
  id: "a1", connection_id: "c1", deployment_id: "d1", label: "RSI rule", symbol: "XAUUSD.m", timeframe: "M1", action: "enter", plan: { side: "buy" }, status: "waiting",
  created_at: "2026-12-04T10:00:00+00:00", expires_at: new Date(Date.now() + 42_000).toISOString(), expires_in_ms: 42_000, order_id: null, ...over,
});

beforeEach(() => {
  vi.mocked(api.listMt5Approvals).mockResolvedValue({ items: [] });
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  vi.useRealTimers();
});

const openTray = () => fireEvent.click(screen.getByRole("button", { name: /^Approvals/ }));

describe("Approvals bell", () => {
  it("has an accessible, empty tray when nothing waits", async () => {
    render(<ApprovalBell />);
    await waitFor(() => expect(api.listMt5Approvals).toHaveBeenCalled());
    expect(screen.getByRole("button", { name: "Approvals, none waiting" })).toBeTruthy();
    openTray();
    expect((await screen.findByRole("status")).textContent).toContain("No orders are waiting");
  });

  it("counts what waits and runs the countdown down, then drops the order", async () => {
    vi.mocked(api.listMt5Approvals).mockResolvedValue({ items: [approval({ expires_at: new Date(Date.now() + 2000).toISOString() })] });
    render(<ApprovalBell />);
    expect(await screen.findByRole("button", { name: "Approvals, 1 waiting" })).toBeTruthy();
    openTray();
    const group = await screen.findByRole("group", { name: "Approval for XAUUSD.m" });
    expect(group.textContent).toContain("RSI rule");
    expect(group.textContent).toContain("buy XAUUSD.m");
    expect(group.textContent).toMatch(/[12] s left/);
    await waitFor(() => expect(screen.queryByRole("group", { name: "Approval for XAUUSD.m" })).toBeNull(), { timeout: 4000 });
    expect(screen.getByRole("button", { name: "Approvals, none waiting" })).toBeTruthy();
  });

  it("approves and rejects through the same calls and shows what the server said", async () => {
    vi.mocked(api.listMt5Approvals).mockResolvedValue({ items: [approval()] });
    vi.mocked(api.approveMt5Order).mockResolvedValue({ approval: approval({ status: "approved" }), order: null, note: "order refused: max_open_positions" });
    vi.mocked(api.rejectMt5Order).mockResolvedValue({ approval: approval({ status: "rejected" }) });
    render(<ApprovalBell />);
    await screen.findByRole("button", { name: "Approvals, 1 waiting" });
    openTray();
    fireEvent.click(await screen.findByRole("button", { name: "Approve" }));
    await waitFor(() => expect(api.approveMt5Order).toHaveBeenCalledWith("a1"));
    expect((await screen.findAllByText(/order refused: max_open_positions/)).length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole("button", { name: "Reject" }));
    await waitFor(() => expect(api.rejectMt5Order).toHaveBeenCalledWith("a1"));
  });

  it("shows the server's message when an approval is too late", async () => {
    vi.mocked(api.listMt5Approvals).mockResolvedValue({ items: [approval()] });
    vi.mocked(api.approveMt5Order).mockRejectedValue(new Error("this request is expired"));
    render(<ApprovalBell />);
    await screen.findByRole("button", { name: "Approvals, 1 waiting" });
    openTray();
    fireEvent.click(await screen.findByRole("button", { name: "Approve" }));
    expect(await screen.findByText("this request is expired")).toBeTruthy();
  });

  it("words an exit request by its position", async () => {
    vi.mocked(api.listMt5Approvals).mockResolvedValue({ items: [approval({ action: "exit", plan: { position_ticket: 9001 } })] });
    render(<ApprovalBell />);
    await screen.findByRole("button", { name: "Approvals, 1 waiting" });
    openTray();
    expect((await screen.findByRole("group", { name: /Approval for/ })).textContent).toContain("close its position 9001");
  });

  it("raises a toast for an approval that arrives later, not for the ones already waiting", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.mocked(api.listMt5Approvals).mockResolvedValue({ items: [approval()] });
    render(<ApprovalBell />);
    await screen.findByRole("button", { name: "Approvals, 1 waiting" });
    expect(screen.queryByText(/Open the bell to decide/)).toBeNull();
    vi.mocked(api.listMt5Approvals).mockResolvedValue({ items: [approval(), approval({ id: "a2", label: "EMA cross", symbol: "EURUSD.m" })] });
    await act(async () => { await vi.advanceTimersByTimeAsync(8000); });
    const toast = await screen.findByText(/EMA cross wants to buy EURUSD.m/);
    expect(within(toast.closest("div") as HTMLElement).getByText(/Open the bell to decide/)).toBeTruthy();
    expect(screen.getByRole("button", { name: "Approvals, 2 waiting" })).toBeTruthy();
  });
});