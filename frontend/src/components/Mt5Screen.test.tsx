// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../api/client";
import * as api from "../api/mt5";
import type { Mt5Connection } from "../api/mt5";
import { Mt5Screen } from "./Mt5Screen";

vi.mock("../api/mt5", () => ({ listMt5Connections: vi.fn(), createMt5Connection: vi.fn(), rotateMt5Token: vi.fn(), deleteMt5Connection: vi.fn() }));

const DEMO_NOTE = "Step 0 only proves the connection. No order can be sent yet (docs/29).";
const REAL_NOTE = "This is not a demo account. Orders will never be sent to it from this app until the owner changes that rule in docs/29.";
const TOKEN = "tok_ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789";

const conn = (over: Partial<Mt5Connection> = {}): Mt5Connection => ({
  id: "c1", label: "Vantage demo", state: "online", last_seen_at: "2026-11-28T04:00:00+00:00", bridge_version: "0.1.0", is_demo: true,
  account: { login: "12345678", server: "Vantage-Demo", name: "Test", currency: "USD", trade_mode: "demo", leverage: 500, balance: "10000.00", equity: "10012.25" },
  terminal: { build: 4000, connected: true, trade_allowed: true, company: "Vantage" },
  quote: { symbol: "EURUSD", bid: "1.08012", ask: "1.08020", time_msc: 1, digits: 5 },
  orders_allowed: false, orders_note: DEMO_NOTE, created_at: "2026-11-28T03:00:00+00:00", ...over,
});
const never = conn({ id: "c0", label: "Fresh", state: "never_seen", last_seen_at: null, bridge_version: "", is_demo: null, account: null, terminal: null, quote: null });

beforeEach(() => {
  Object.assign(navigator, { clipboard: { writeText: vi.fn().mockResolvedValue(undefined) } });
  vi.mocked(api.listMt5Connections).mockResolvedValue({ items: [conn()] });
});
afterEach(() => { cleanup(); vi.useRealTimers(); vi.resetAllMocks(); window.localStorage.clear(); window.sessionStorage.clear(); });

const card = (name: string) => screen.findByRole("article", { name: `MT5 connection ${name}` });

describe("MT5 screen: list", () => {
  it("shows the DEMO ONLY badge, never GLOBAL-SIM, and the how-to with the bridge file", async () => {
    render(<Mt5Screen />);
    await card("Vantage demo");
    expect(screen.getByText("DEMO ONLY")).toBeTruthy();
    expect(screen.queryByText("GLOBAL-SIM")).toBeNull();
    const howTo = screen.getByRole("region", { name: "How to connect" });
    expect(within(howTo).getAllByRole("listitem")).toHaveLength(6);
    expect(within(howTo).getByText("mt5/AlgoBridge.mq5")).toBeTruthy();
  });

  it("shows an online demo connection: account, IST time, version, quote to its digits, and the orders note", async () => {
    render(<Mt5Screen />);
    const c = within(await card("Vantage demo"));
    expect(c.getByText("Online")).toBeTruthy();
    expect(c.getByText("Demo account")).toBeTruthy();
    expect(c.getByText("12345678")).toBeTruthy();
    expect(c.getByText("Vantage-Demo")).toBeTruthy();
    expect(c.getByText("1:500")).toBeTruthy();
    expect(c.getByText("10,000.00 USD")).toBeTruthy();
    expect(c.getByText("10,012.25 USD")).toBeTruthy();
    expect(c.getByText("0.1.0")).toBeTruthy();
    expect(c.getByText(/9:30 IST/)).toBeTruthy();
    expect(c.getByText("EURUSD")).toBeTruthy();
    expect(c.getByText(/bid 1\.08012 · ask 1\.08020/)).toBeTruthy();
    expect(c.getByText(DEMO_NOTE)).toBeTruthy();
    expect(c.queryByRole("alert")).toBeNull();
  });

  it("shows an offline connection", async () => {
    vi.mocked(api.listMt5Connections).mockResolvedValue({ items: [conn({ state: "offline" })] });
    render(<Mt5Screen />);
    expect(within(await card("Vantage demo")).getByText("Offline")).toBeTruthy();
  });

  it("shows a never-seen connection with no account, no quote and no guess about demo", async () => {
    vi.mocked(api.listMt5Connections).mockResolvedValue({ items: [never] });
    render(<Mt5Screen />);
    const c = within(await card("Fresh"));
    expect(c.getByText("Never seen")).toBeTruthy();
    expect(c.getByText("Demo status unknown")).toBeTruthy();
    expect(c.getByText("Not yet")).toBeTruthy();
    expect(c.getByText("Not reported yet")).toBeTruthy();
    expect(c.getByText("No quote yet")).toBeTruthy();
    expect(c.getByText(DEMO_NOTE)).toBeTruthy();
    expect(c.queryByRole("alert")).toBeNull();
  });

  it("shows a danger banner with the connection's own note when the account is not a demo", async () => {
    vi.mocked(api.listMt5Connections).mockResolvedValue({ items: [conn({ is_demo: false, orders_note: REAL_NOTE, account: { ...conn().account!, trade_mode: "real" } })] });
    render(<Mt5Screen />);
    const c = within(await card("Vantage demo"));
    const banner = c.getByRole("alert");
    expect(banner.className).toContain("banner-danger");
    expect(banner.textContent).toContain(REAL_NOTE);
    expect(c.getAllByText(REAL_NOTE)).toHaveLength(1);
    expect(c.getByText("NOT A DEMO ACCOUNT")).toBeTruthy();
  });

  it("shows outside text as plain text, never as markup or a link", async () => {
    const evil = conn({
      label: "<img src=x onerror=alert(1)>", account: { ...conn().account!, server: "<a href='http://evil.example'>srv</a>", login: "1" },
      quote: { symbol: "<b>EUR</b>", bid: "1.1", ask: "1.2", time_msc: 1, digits: 1 },
    });
    vi.mocked(api.listMt5Connections).mockResolvedValue({ items: [evil] });
    const { container } = render(<Mt5Screen />);
    await screen.findByText("<img src=x onerror=alert(1)>");
    expect(screen.getByText("<a href='http://evil.example'>srv</a>")).toBeTruthy();
    expect(screen.getByText("<b>EUR</b>")).toBeTruthy();
    expect(container.querySelector("img, b, a[href*='evil']")).toBeNull();
  });

  it("says so when there are none, and shows a load error with Retry", async () => {
    vi.mocked(api.listMt5Connections).mockResolvedValue({ items: [] });
    const { unmount } = render(<Mt5Screen />);
    expect(await screen.findByText(/No MT5 connections yet/)).toBeTruthy();
    unmount();
    vi.mocked(api.listMt5Connections).mockRejectedValueOnce(new ApiError(500, "HTTP_ERROR", "MT5 service unavailable")).mockResolvedValue({ items: [conn()] });
    render(<Mt5Screen />);
    expect(await screen.findByText("MT5 service unavailable")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    await card("Vantage demo");
  });
});

describe("MT5 screen: refresh", () => {
  it("refreshes every 3 seconds and keeps the last list when a refresh fails", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    render(<Mt5Screen />);
    await card("Vantage demo");
    expect(api.listMt5Connections).toHaveBeenCalledTimes(1);
    vi.mocked(api.listMt5Connections).mockResolvedValue({ items: [conn({ quote: { symbol: "EURUSD", bid: "1.08100", ask: "1.08110", time_msc: 2, digits: 5 } })] });
    await act(async () => { await vi.advanceTimersByTimeAsync(3000); });
    expect(api.listMt5Connections).toHaveBeenCalledTimes(2);
    expect(await screen.findByText(/bid 1\.08100/)).toBeTruthy();
    vi.mocked(api.listMt5Connections).mockRejectedValue(new Error("offline"));
    await act(async () => { await vi.advanceTimersByTimeAsync(3000); });
    expect(await screen.findByText("offline")).toBeTruthy();
    expect(screen.getByText(/bid 1\.08100/)).toBeTruthy();
  });

  it("stops refreshing when the screen is left", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const { unmount } = render(<Mt5Screen />);
    await card("Vantage demo");
    unmount();
    await vi.advanceTimersByTimeAsync(9000);
    expect(api.listMt5Connections).toHaveBeenCalledTimes(1);
  });
});

describe("MT5 screen: the pairing token", () => {
  const open = async () => { render(<Mt5Screen />); await card("Vantage demo"); };
  const create = async (label = "Second demo") => {
    fireEvent.change(screen.getByLabelText("Label"), { target: { value: label } });
    fireEvent.click(screen.getByRole("button", { name: "New connection" }));
    return screen.findByRole("dialog", { name: "Pairing token" });
  };

  it("keeps New connection off until there is a label, and creates with that label", async () => {
    vi.mocked(api.createMt5Connection).mockResolvedValue({ connection: conn({ id: "c2", label: "Second demo" }), token: TOKEN });
    await open();
    expect((screen.getByRole("button", { name: "New connection" }) as HTMLButtonElement).disabled).toBe(true);
    const dialog = await create();
    expect(api.createMt5Connection).toHaveBeenCalledWith("Second demo");
    expect(within(dialog).getByText("Copy it now; it is not shown again.")).toBeTruthy();
    expect(within(dialog).getByLabelText("Pairing token").textContent).toBe(TOKEN);
    expect((screen.getByLabelText("Label") as HTMLInputElement).value).toBe("");
  });

  it("copies the token with the Copy button", async () => {
    vi.mocked(api.createMt5Connection).mockResolvedValue({ connection: conn({ id: "c2" }), token: TOKEN });
    await open();
    const dialog = await create();
    fireEvent.click(within(dialog).getByRole("button", { name: "Copy" }));
    await waitFor(() => expect(navigator.clipboard.writeText).toHaveBeenCalledWith(TOKEN));
    expect(await screen.findByText("Token copied.")).toBeTruthy();
  });

  it("says when it could not copy and leaves the token to copy by hand", async () => {
    vi.mocked(api.createMt5Connection).mockResolvedValue({ connection: conn({ id: "c2" }), token: TOKEN });
    vi.mocked(navigator.clipboard.writeText).mockRejectedValue(new Error("denied"));
    await open();
    const dialog = await create();
    fireEvent.click(within(dialog).getByRole("button", { name: "Copy" }));
    expect(await screen.findByText("Could not copy. Select the token and copy it by hand.")).toBeTruthy();
    expect(within(dialog).getByLabelText("Pairing token").textContent).toBe(TOKEN);
  });

  it("never shows or stores the token after the dialog closes, even while the list refreshes", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.mocked(api.createMt5Connection).mockResolvedValue({ connection: conn({ id: "c2", label: "Second demo" }), token: TOKEN });
    await open();
    const dialog = await create();
    fireEvent.click(within(dialog).getByRole("button", { name: "Done, I copied it" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await act(async () => { await vi.advanceTimersByTimeAsync(6000); });
    expect(document.body.textContent).not.toContain(TOKEN);
    expect(JSON.stringify({ ...window.localStorage })).not.toContain(TOKEN);
    expect(JSON.stringify({ ...window.sessionStorage })).not.toContain(TOKEN);
    expect(window.location.href).not.toContain(TOKEN);
  });

  it("also drops the token when the dialog is closed with Escape", async () => {
    vi.mocked(api.createMt5Connection).mockResolvedValue({ connection: conn({ id: "c2" }), token: TOKEN });
    await open();
    await create();
    fireEvent.keyDown(document, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(document.body.textContent).not.toContain(TOKEN);
  });

  it("shows a creation error and no token", async () => {
    vi.mocked(api.createMt5Connection).mockRejectedValue(new ApiError(422, "VALIDATION_ERROR", "label is too long"));
    await open();
    fireEvent.change(screen.getByLabelText("Label"), { target: { value: "x" } });
    fireEvent.click(screen.getByRole("button", { name: "New connection" }));
    expect(await screen.findByText("label is too long")).toBeTruthy();
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});

describe("MT5 screen: new token and delete", () => {
  const open = async () => { render(<Mt5Screen />); return within(await card("Vantage demo")); };

  it("asks before making a new token, says the bridge stops, then shows the new token once", async () => {
    vi.mocked(api.rotateMt5Token).mockResolvedValue({ token: TOKEN });
    const c = await open();
    fireEvent.click(c.getByRole("button", { name: "New token" }));
    const confirm = await screen.findByRole("dialog", { name: "New token" });
    expect(within(confirm).getByText(/The bridge stops until the new token is pasted in/)).toBeTruthy();
    expect(api.rotateMt5Token).not.toHaveBeenCalled();
    fireEvent.click(within(confirm).getByRole("button", { name: "Make a new token" }));
    const dialog = await screen.findByRole("dialog", { name: "Pairing token" });
    expect(api.rotateMt5Token).toHaveBeenCalledWith("c1");
    expect(within(dialog).getByLabelText("Pairing token").textContent).toBe(TOKEN);
    expect(within(dialog).getByText("Copy it now; it is not shown again.")).toBeTruthy();
    fireEvent.click(within(dialog).getByRole("button", { name: "Done, I copied it" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(document.body.textContent).not.toContain(TOKEN);
  });

  it("does nothing when the new-token confirm is cancelled", async () => {
    const c = await open();
    fireEvent.click(c.getByRole("button", { name: "New token" }));
    fireEvent.click(within(await screen.findByRole("dialog", { name: "New token" })).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(api.rotateMt5Token).not.toHaveBeenCalled();
  });

  it("shows a rotate error and no token", async () => {
    vi.mocked(api.rotateMt5Token).mockRejectedValue(new ApiError(404, "NOT_FOUND", "connection not found"));
    const c = await open();
    fireEvent.click(c.getByRole("button", { name: "New token" }));
    fireEvent.click(within(await screen.findByRole("dialog", { name: "New token" })).getByRole("button", { name: "Make a new token" }));
    expect(await screen.findByText("connection not found")).toBeTruthy();
    expect(screen.queryByLabelText("Pairing token")).toBeNull();
  });

  it("deletes only after a confirm, then refreshes the list", async () => {
    vi.mocked(api.deleteMt5Connection).mockResolvedValue(null);
    const c = await open();
    fireEvent.click(c.getByRole("button", { name: "Delete" }));
    const confirm = await screen.findByRole("dialog", { name: "Delete connection" });
    expect(api.deleteMt5Connection).not.toHaveBeenCalled();
    vi.mocked(api.listMt5Connections).mockResolvedValue({ items: [] });
    fireEvent.click(within(confirm).getByRole("button", { name: "Delete" }));
    expect(await screen.findByText("Deleted Vantage demo.")).toBeTruthy();
    expect(api.deleteMt5Connection).toHaveBeenCalledWith("c1");
    expect(await screen.findByText(/No MT5 connections yet/)).toBeTruthy();
  });

  it("shows a delete error and keeps the connection", async () => {
    vi.mocked(api.deleteMt5Connection).mockRejectedValue(new ApiError(404, "NOT_FOUND", "already gone"));
    const c = await open();
    fireEvent.click(c.getByRole("button", { name: "Delete" }));
    fireEvent.click(within(await screen.findByRole("dialog", { name: "Delete connection" })).getByRole("button", { name: "Delete" }));
    expect(await screen.findByText("already gone")).toBeTruthy();
    expect(screen.getByRole("article", { name: "MT5 connection Vantage demo" })).toBeTruthy();
  });
});
