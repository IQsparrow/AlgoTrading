// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "../../api/indiaOrderflow";
import type { FeedCapabilities, IndiaContract, IndiaFeed, IndiaHealth, IndiaProvider } from "../../api/indiaOrderflow";
import { contractName } from "../../lib/indiaOrderflow";
import { IndiaFlowPanel } from "./IndiaFlowPanel";

vi.mock("../../api/indiaOrderflow", () => ({ openIndiaDom: vi.fn(() => () => undefined), openIndiaHeatmap: vi.fn(() => () => undefined), getIndiaFeed: vi.fn(), getIndiaProviders: vi.fn(), startIndiaFeed: vi.fn(), stopIndiaFeed: vi.fn(), getIndiaWatchList: vi.fn(() => new Promise(() => undefined)) }));

const can: FeedCapabilities = { provider: "UPSTOX_STANDARD", label: "Upstox (free standard feed)", simulated: false, depth_levels: 5, sequence: false, trades: "NONE", open_interest: true, flow_state: "NOT_YET_TESTED", cost_note: "" };
const made = { ...can, provider: "SIMULATED", label: "Simulated Indian market (no network)", simulated: true };
const upstox: IndiaProvider = { id: "upstox", label: can.label, simulated: false, missing: "", capabilities: can };
const simulated: IndiaProvider = { id: "simulated", label: made.label, simulated: true, missing: "", capabilities: made };
const future: IndiaContract = {
  id: "NSE_FO:NIFTY:2026-12-29:FUT", underlying: "NIFTY", kind: "FUT", expiry: "2026-12-29", strike: null, lot_size: 65, tick_size: "0.1", depth_levels: 5, heatmap_minutes: 60, quality: "PROVIDER_AGGREGATED", reason: "",
  last_message_ms: Date.UTC(2026, 11, 29, 4, 15, 5), delay_ms: 42, updates_last_minute: 118, invalid: 1, last_price: "24000.5", day_volume: 1234567, open_interest: 90000, bid_levels: 5, ask_levels: 5,
  check: { volume_steps: 10, every_trade: "NOT_YET_TESTED" },
};
const index: IndiaContract = { ...future, id: "NSE_INDEX:NIFTY", kind: "INDEX", expiry: null, invalid: 0, bid_levels: 0, ask_levels: 0, quality: "UNKNOWN", reason: "market closed", last_price: null };
const health: IndiaHealth = {
  state: "LIVE", reason: "", provider: can, messages: 5321, invalid: 2, reconnects: 1, last_message_ms: Date.UTC(2026, 11, 29, 4, 15, 5), max_delay_ms: 180, left_out: [], instruments: [future, index],
  faults: [{ kind: "disconnect", detail: "the feed failed (OSError)", started_ms: Date.UTC(2026, 11, 29, 4, 0), ended_ms: Date.UTC(2026, 11, 29, 4, 0, 4), state: "repaired", repeats: 2 }],
};
const off: IndiaFeed = { enabled: true, running: false, source: null, mine: true, problem: "", not_listed: [], health: null };
const on: IndiaFeed = { ...off, running: true, source: "upstox", health };
const open = (role: string | null = "owner", tab = "health") => { const go = vi.fn(); render(<IndiaFlowPanel role={role} tab={tab} onOpenConnections={go} />); return go; };

afterEach(cleanup);
beforeEach(() => {
  vi.mocked(api.getIndiaFeed).mockReset().mockResolvedValue(off);
  vi.mocked(api.getIndiaProviders).mockReset().mockResolvedValue([upstox, simulated]);
  vi.mocked(api.startIndiaFeed).mockReset().mockResolvedValue(on);
  vi.mocked(api.stopIndiaFeed).mockReset().mockResolvedValue(off);
});

describe("Indian order flow", () => {
  it("is for the owner only, and asks the server for nothing otherwise", () => {
    open("member");
    expect(screen.getByText(/for the server owner only/)).toBeTruthy();
    expect(api.getIndiaFeed).not.toHaveBeenCalled();
  });

  it("starts Upstox, shows its health and stops it", async () => {
    open();
    const start = await screen.findByRole("button", { name: "Start" });
    await waitFor(() => expect((start as HTMLButtonElement).disabled).toBe(false));
    vi.mocked(api.getIndiaFeed).mockResolvedValue(on);
    fireEvent.click(start);
    expect(await screen.findByText("Connected")).toBeTruthy();
    expect(api.startIndiaFeed).toHaveBeenCalledWith("upstox");
    expect(screen.getByText("REAL")).toBeTruthy();
    const summary = within(screen.getByRole("region", { name: "Feed health" }));
    expect(summary.getByText("09:45:05")).toBeTruthy(); // 04:15:05 UTC in IST
    expect(summary.getByText("5,321")).toBeTruthy();
    expect(summary.getByText("3")).toBeTruthy(); // two bad messages and one bad book
    expect(summary.getByText("Not known yet")).toBeTruthy();
    expect(summary.getByText(/never says who bought or sold/)).toBeTruthy();
    const table = within(screen.getByRole("table", { name: "Contracts on the feed" }));
    expect(table.getByText("NIFTY future, 29 Dec")).toBeTruthy();
    expect(table.getByText("24,000.50")).toBeTruthy();
    expect(table.getByText("5 / 5")).toBeTruthy();
    expect(table.getByText("market closed")).toBeTruthy();
    expect(within(screen.getByRole("table", { name: "Faults of the Indian feed" })).getByText("the feed failed (OSError) (3 times)")).toBeTruthy();
    vi.mocked(api.getIndiaFeed).mockResolvedValue(off);
    fireEvent.click(screen.getByRole("button", { name: "Stop" }));
    expect(await screen.findByText(/The feed is stopped/)).toBeTruthy();
  });

  it("says when no token is saved, leads to Connections, and still offers the simulated market", async () => {
    vi.mocked(api.getIndiaProviders).mockResolvedValue([{ ...upstox, missing: "No Upstox token is saved. Add it in Settings, Connections, Brokers." }, simulated]);
    const go = open();
    expect(await screen.findByText(/No Upstox token is saved/)).toBeTruthy();
    expect((screen.getByRole("button", { name: "Start" }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Open Connections" }));
    expect(go).toHaveBeenCalled();
    fireEvent.change(screen.getByLabelText("Source"), { target: { value: "simulated" } });
    expect(screen.queryByText(/No Upstox token is saved/)).toBeNull();
    vi.mocked(api.startIndiaFeed).mockResolvedValue({ ...on, source: "simulated", health: { ...health, provider: made } });
    fireEvent.click(screen.getByRole("button", { name: "Start" }));
    expect(await screen.findByText("SYNTHETIC")).toBeTruthy();
    expect(api.startIndiaFeed).toHaveBeenCalledWith("simulated");
  });

  it("names an ended token and offers Start again", async () => {
    vi.mocked(api.getIndiaFeed).mockResolvedValue({ ...on, running: false, health: { ...health, state: "TOKEN_ENDED", reason: "Upstox refused the token" } });
    open();
    expect(await screen.findByText("Token ended")).toBeTruthy();
    expect(screen.getByRole("alert").textContent).toContain("Upstox refused the token");
    expect(screen.getByRole("button", { name: "Start" })).toBeTruthy();
  });

  it("shows nothing of another owner's feed", async () => {
    vi.mocked(api.getIndiaFeed).mockResolvedValue({ ...on, mine: false, health: null });
    open();
    expect(await screen.findByText(/Another owner's feed is running/)).toBeTruthy();
    expect(screen.queryByRole("table")).toBeNull();
  });

  it("takes old numbers off the screen when the server cannot be read, and shows a refused start", async () => {
    vi.mocked(api.getIndiaFeed).mockRejectedValue(new Error("down"));
    open();
    expect(await screen.findByText("Could not read the feed: down")).toBeTruthy();
    expect(screen.queryByText("Connected")).toBeNull();
    cleanup();
    vi.mocked(api.getIndiaFeed).mockResolvedValue(off);
    vi.mocked(api.startIndiaFeed).mockRejectedValue(new Error("Another owner's feed is running. Stop it first."));
    open();
    const start = await screen.findByRole("button", { name: "Start" });
    await waitFor(() => expect((start as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(start);
    expect(await screen.findByText(/Stop it first/)).toBeTruthy();
  });

  it("keeps the state and the switch above the DOM tab too", async () => {
    const call = { ...future, id: "CALL", kind: "CE" as const, strike: "24000" };
    vi.mocked(api.getIndiaFeed).mockResolvedValue({ ...on, health: { ...health, instruments: [index, future, call] } });
    open("owner", "dom");
    expect(await screen.findByRole("region", { name: "Price ladder" })).toBeTruthy();
    expect(screen.getByText("REAL")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Stop" })).toBeTruthy();
    expect(screen.queryByRole("region", { name: "Feed health" })).toBeNull();
    const contract = screen.getByLabelText("Contract") as HTMLSelectElement;
    expect([...contract.options].map((o) => o.textContent)).toEqual(["NIFTY future, 29 Dec", "NIFTY 24000 call, 29 Dec"]); // an index has no book
    expect(vi.mocked(api.openIndiaDom).mock.lastCall?.[0]).toBe(future.id);
    fireEvent.change(contract, { target: { value: "CALL" } });
    expect(vi.mocked(api.openIndiaDom).mock.lastCall?.[0]).toBe("CALL");
  });

  it("keeps the chosen contract from the DOM to the heatmap", async () => {
    vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null);
    const call = { ...future, id: "CALL", kind: "CE" as const, strike: "24000" };
    vi.mocked(api.getIndiaFeed).mockResolvedValue({ ...on, health: { ...health, instruments: [index, future, call] } });
    const { rerender } = render(<IndiaFlowPanel role="owner" tab="dom" onOpenConnections={vi.fn()} />);
    fireEvent.change(await screen.findByLabelText("Contract"), { target: { value: "CALL" } });
    rerender(<IndiaFlowPanel role="owner" tab="heatmap" onOpenConnections={vi.fn()} />);
    expect(screen.getByRole("region", { name: "Heatmap" })).toBeTruthy();
    expect(vi.mocked(api.openIndiaHeatmap).mock.lastCall?.[0]).toBe("CALL");
  });

  it("offers the watch list with the feed off, and names what the contract file does not have", async () => {
    open("owner", "watch");
    expect(await screen.findByText("Loading the watch list…")).toBeTruthy();
    expect(screen.queryByText(/The feed is stopped/)).toBeNull();
    cleanup();
    vi.mocked(api.getIndiaFeed).mockResolvedValue({ ...on, not_listed: ["GONE"] });
    open("owner", "watch");
    expect(await screen.findByText(/not followed: GONE/)).toBeTruthy();
    expect(screen.queryByLabelText("Contract")).toBeNull();
  });

  it("names contracts in words", () => {
    expect(contractName({ underlying: "NIFTY", kind: "CE", expiry: "2026-12-29", strike: "24000.0" })).toBe("NIFTY 24000 call, 29 Dec");
    expect(contractName({ underlying: "BANKNIFTY", kind: "INDEX", expiry: null, strike: null })).toBe("BANKNIFTY index");
  });
});
