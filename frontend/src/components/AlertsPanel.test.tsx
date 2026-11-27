// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "../api/alerts";
import { AlertsPanel } from "./AlertsPanel";

vi.mock("../api/alerts", () => ({ getAlertStatus: vi.fn(), sendTestAlert: vi.fn() }));

beforeEach(() => {
  vi.mocked(api.getAlertStatus).mockResolvedValue({ channels: ["telegram"], throttle_seconds: 300, daily_summary: true });
});
afterEach(() => { cleanup(); vi.resetAllMocks(); });

describe("AlertsPanel", () => {
  it("disables the test button for a member and says Owner only", async () => {
    render(<AlertsPanel role="member" />);
    await screen.findByText(/Telegram on/);
    const send = screen.getByRole("button", { name: "Send test alert" }) as HTMLButtonElement;
    expect(send.disabled).toBe(true);
    expect(screen.getByText("Owner only")).toBeTruthy();
    fireEvent.click(send);
    expect(api.sendTestAlert).not.toHaveBeenCalled();
  });

  it("lets the owner send a test alert and shows the outcome", async () => {
    vi.mocked(api.sendTestAlert).mockResolvedValue({ configured: true, results: [{ channel: "telegram", ok: true, error: "" }] });
    render(<AlertsPanel role="owner" />);
    await screen.findByText(/Telegram on/);
    fireEvent.click(screen.getByRole("button", { name: "Send test alert" }));
    await waitFor(() => expect(api.sendTestAlert).toHaveBeenCalledOnce());
    expect(await screen.findByText("Test alert sent on Telegram.")).toBeTruthy();
  });

  it("shows loading, then an error with Retry", async () => {
    vi.mocked(api.getAlertStatus).mockRejectedValueOnce(new Error("no status"));
    render(<AlertsPanel role="owner" />);
    expect(await screen.findByText("no status")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText(/Telegram on/)).toBeTruthy();
  });
});
