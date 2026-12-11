// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as fno from "../api/fno";
import type { ChainRow, OptionChain as ChainData } from "../api/types";
import type { Underlying } from "../api/fno";
import { ApiError } from "../api/client";
import { OptionChain } from "./OptionChain";

vi.mock("../api/fno", () => ({ getLiveChain: vi.fn(), getSyntheticChain: vi.fn(), listLiveExpiries: vi.fn(), listSyntheticExpiries: vi.fn(), listUnderlyings: vi.fn() }));

const row = (strike: string, right: "CE" | "PE"): ChainRow => ({
  symbol: `NIFTY-${strike}-${right}`, right, strike, premium: "101.256", bid: null, ask: null, oi: "125000", iv: "0.2034",
  delta: right === "CE" ? "0.5123" : "-0.4877", gamma: "0.000123", theta: "-3.2", vega: "11.1",
});
const chain: ChainData = {
  underlying: "NIFTY", expiry: "2099-12-03", as_of: "2099-11-27", spot: "24012.50", strike_step: "100", atm_strike: "24000",
  data_source: "synthetic", iv_source: "assumed", rates_status: "RATES_TO_REVIEW", caveat: "Placeholder volatility.",
  rows: ["23900", "24000", "24100"].flatMap((s) => [row(s, "CE"), row(s, "PE")]),
};

beforeEach(() => {
  vi.mocked(fno.listSyntheticExpiries).mockResolvedValue({ underlying: "NIFTY", expiries: ["2099-12-03", "2099-12-10"] });
  vi.mocked(fno.getSyntheticChain).mockResolvedValue(chain);
});
afterEach(() => { cleanup(); vi.resetAllMocks(); });

describe("Option chain", () => {
  it("shows labels, spot, grouped calls and puts, and marks ATM and in-the-money cells", async () => {
    render(<OptionChain />);
    const labels = await screen.findByLabelText("Chain labels");
    expect(within(labels).getByText("SYNTHETIC")).toBeTruthy();
    expect(within(labels).getByText("IV assumed")).toBeTruthy();
    expect(screen.getByText("24,012.50")).toBeTruthy();
    expect(screen.getByText(/IV is an assumed placeholder/)).toBeTruthy();
    const table = screen.getByRole("region", { name: "Option chain" });
    expect(within(table).getByText("CALLS")).toBeTruthy();
    expect(within(table).getByText("PUTS")).toBeTruthy();
    expect(within(table).getAllByText("20.3%").length).toBe(6);
    expect(within(table).getByText("ATM")).toBeTruthy();
    const atm = within(table).getByRole("button", { name: "Strike 24,000 details" }).closest("tr");
    expect(atm?.className).toContain("chain-atm");
    // spot 24012.50: the 23,900 call and the 24,100 put are in the money; 24,000 is not for a put.
    const itm = (strike: string) => within(within(table).getByRole("button", { name: `Strike ${strike} details` }).closest("tr") as HTMLElement)
      .getAllByRole("cell").map((c) => c.className.includes("chain-itm"));
    expect(itm("23,900")).toEqual([true, true, true, true, true, true, false, false, false, false, false, false, false]);
    expect(itm("24,100")).toEqual([false, false, false, false, false, false, false, true, true, true, true, true, true]);
  });

  it("opens the Greeks drawer and sends Use in strategy with the side", async () => {
    const onUse = vi.fn();
    render(<OptionChain onUseInStrategy={onUse} />);
    fireEvent.click(await screen.findByRole("button", { name: "Strike 24,000 details" }));
    const drawer = await screen.findByRole("dialog");
    expect(within(drawer).getByText("NIFTY 2099-12-03 24,000")).toBeTruthy();
    const call = within(drawer).getByLabelText("CE detail");
    expect(within(call).getByText("0.5123")).toBeTruthy();
    expect(within(call).getByText("0.000123")).toBeTruthy();
    expect(within(call).getByText("−3.2000")).toBeTruthy();
    fireEvent.click(within(drawer).getByRole("button", { name: "Use PE in strategy" }));
    expect(onUse).toHaveBeenCalledWith("PE");
  });

  it("shows an empty state when no expiry is listed", async () => {
    vi.mocked(fno.listSyntheticExpiries).mockResolvedValue({ underlying: "NIFTY", expiries: [] });
    render(<OptionChain />);
    expect(await screen.findByText("No expiries available.")).toBeTruthy();
    expect(fno.getSyntheticChain).not.toHaveBeenCalled();
  });

  it("shows a loading note, then an error with Retry that reloads", async () => {
    vi.mocked(fno.getSyntheticChain).mockRejectedValueOnce(new Error("chain failed"));
    render(<OptionChain />);
    expect(screen.getByText("Loading option chain...")).toBeTruthy();
    expect(await screen.findByText("chain failed")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByLabelText("Chain labels")).toBeTruthy();
  });

  it("picks any underlying from the list and opens a real-only name on its live chain", async () => {
    const finnifty: Underlying = { key: "FINNIFTY", display_name: "Nifty Financial Services", kind: "index", exchange: "NSE", segment: "NFO", active: true, sample: false,
      source: "scrip_master", aliases: [], strike_step: "50", lot_size: 65, spot_instrument_id: null, spot_symbol: null, first_seen: null, last_seen: null };
    vi.mocked(fno.listUnderlyings).mockResolvedValue({ items: [finnifty], total: 1, limit: 50, offset: 0 });
    vi.mocked(fno.listLiveExpiries).mockResolvedValue({ underlying: "FINNIFTY", expiries: ["2026-12-29"] });
    vi.mocked(fno.getLiveChain).mockResolvedValue({ ...chain, underlying: "FINNIFTY", expiry: "2026-12-29", data_source: "flattrade_live", iv_source: "market" });
    render(<OptionChain />);
    await screen.findByLabelText("Chain labels");
    fireEvent.focus(screen.getByRole("combobox", { name: "Underlying" }));
    fireEvent.click(await screen.findByRole("option", { name: /FINNIFTY/ }));
    await waitFor(() => expect(fno.getLiveChain).toHaveBeenCalledWith("FINNIFTY", "2026-12-29", 10));
    expect(fno.listLiveExpiries).toHaveBeenCalledWith("FINNIFTY");
    expect(screen.getByRole("tab", { name: /As-of snapshot/ }).hasAttribute("disabled")).toBe(true);
    expect(screen.getByRole("tab", { name: /Live/ }).getAttribute("aria-selected")).toBe("true");
    expect(screen.getByText(/FINNIFTY has the live chain only/)).toBeTruthy();
    expect(fno.getSyntheticChain).toHaveBeenCalledTimes(1);
  });

  it("waits with a note on NO_PRICE_YET, then shows future, PCR, max pain, OI change and quote age", async () => {
    const finnifty: Underlying = { key: "FINNIFTY", display_name: "Nifty Financial Services", kind: "index", exchange: "NSE", segment: "NFO", active: true, sample: false,
      source: "scrip_master", aliases: [], strike_step: "50", lot_size: 65, spot_instrument_id: null, spot_symbol: null, first_seen: null, last_seen: null };
    vi.mocked(fno.listUnderlyings).mockResolvedValue({ items: [finnifty], total: 1, limit: 50, offset: 0 });
    vi.mocked(fno.listLiveExpiries).mockResolvedValue({ underlying: "FINNIFTY", expiries: ["2026-12-29"] });
    const live: ChainData = {
      ...chain, underlying: "FINNIFTY", expiry: "2026-12-29", data_source: "flattrade_live", iv_source: "market",
      futures_price: "24100.5", futures_symbol: "FINNIFTY-FUT", futures_expiry: "2026-12-29", put_call_ratio: "0.87", max_pain: "24000", rest_error: null,
      rows: chain.rows.map((r) => ({ ...r, oi_change: r.strike === "24000" ? "500" : null, quote_age_seconds: 2.4 })),
    };
    vi.mocked(fno.getLiveChain)
      .mockRejectedValueOnce(new ApiError(503, "NO_PRICE_YET", "No FINNIFTY price yet; retry in a few seconds."))
      .mockResolvedValue(live);
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      render(<OptionChain />);
      await screen.findByLabelText("Chain labels");
      fireEvent.focus(screen.getByRole("combobox", { name: "Underlying" }));
      fireEvent.click(await screen.findByRole("option", { name: /FINNIFTY/ }));
      expect(await screen.findByText(/No FINNIFTY price yet.*Retrying by itself/)).toBeTruthy();
      expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
      await vi.advanceTimersByTimeAsync(3100);
      expect(await screen.findByText("PCR")).toBeTruthy();
      expect(screen.queryByText(/Retrying by itself/)).toBeNull();
      expect(screen.getByText(/Max pain/)).toBeTruthy();
      fireEvent.click(screen.getByRole("button", { name: "Strike 24,000 details" }));
      const ce = await screen.findByRole("region", { name: "CE detail" }).catch(() => screen.getByLabelText("CE detail"));
      expect(within(ce).getByText("OI change")).toBeTruthy();
      expect(within(ce).getByText("2 s")).toBeTruthy();
    } finally {
      vi.useRealTimers();
    }
  });

  it("keeps the as-of snapshot for a sample underlying", async () => {
    vi.mocked(fno.listUnderlyings).mockResolvedValue({ items: [{ key: "TCS", display_name: "TCS", kind: "stock", exchange: "NSE", segment: "NFO", active: true, sample: true,
      source: "synthetic_sample", aliases: [], strike_step: null, lot_size: 175, spot_instrument_id: null, spot_symbol: null, first_seen: null, last_seen: null }], total: 1, limit: 50, offset: 0 });
    render(<OptionChain />);
    await screen.findByLabelText("Chain labels");
    fireEvent.focus(screen.getByRole("combobox", { name: "Underlying" }));
    fireEvent.click(await screen.findByRole("option", { name: /TCS/ }));
    await waitFor(() => expect(fno.getSyntheticChain).toHaveBeenCalledWith("TCS", expect.any(String), expect.any(String)));
    expect(screen.getByRole("tab", { name: /As-of snapshot/ }).hasAttribute("disabled")).toBe(false);
  });

  it("polls live mode every 3 s and never the as-of snapshot", async () => {
    const spy = vi.spyOn(window, "setInterval");
    vi.mocked(fno.listLiveExpiries).mockResolvedValue({ underlying: "NIFTY", expiries: ["2099-12-03"] });
    vi.mocked(fno.getLiveChain).mockResolvedValue({ ...chain, data_source: "flattrade_live", iv_source: "market" });
    render(<OptionChain />);
    await screen.findByLabelText("Chain labels");
    expect(spy).not.toHaveBeenCalledWith(expect.any(Function), 3000);
    fireEvent.click(screen.getByRole("tab", { name: /Live/ }));
    await waitFor(() => expect(screen.getByText("REAL")).toBeTruthy());
    expect(screen.getByText("IV market")).toBeTruthy();
    expect(spy).toHaveBeenCalledWith(expect.any(Function), 3000);
    spy.mockRestore();
  });

  it("live mode with no broker session shows the log-in note, asks for no chain, and starts by itself after login", async () => {
    const status = (connected: boolean) => ({
      broker_id: "flattrade", restart_needed: false,
      session: { connected, issued_at: null, expires_at: connected ? "2099-12-12T18:00:00Z" : null },
      feed: { state: connected ? "CONNECTED" : "NO_TOKEN", last_message_at: null, last_message_age_seconds: null, stale: false, subscriptions: 0, last_error: "" },
      runner: { owns_lock: false, last_run_at: null, watching: 0, last_error: "", last_summary: {} },
      feed_limits: { stale_seconds: 10, quote_max_age_option_seconds: 10, quote_max_age_future_seconds: 10 },
    });
    vi.mocked(fno.listLiveExpiries).mockResolvedValue({ underlying: "NIFTY", expiries: ["2099-12-03"] });
    vi.mocked(fno.getLiveChain).mockResolvedValue({ ...chain, data_source: "flattrade_live", iv_source: "market" });
    const { rerender } = render(<OptionChain session={status(false)} />);
    await screen.findByLabelText("Chain labels");
    fireEvent.click(screen.getByRole("tab", { name: /Live/ }));
    expect(await screen.findByText(/Not connected, log in \(Flattrade session not logged in today\)/)).toBeTruthy();
    expect(screen.getByRole("button", { name: "Open Connections" })).toBeTruthy();
    expect(screen.queryByText(/Loading option chain/)).toBeNull();
    expect(fno.getLiveChain).not.toHaveBeenCalled();
    rerender(<OptionChain session={status(true)} />);
    await waitFor(() => expect(fno.getLiveChain).toHaveBeenCalledWith("NIFTY", "2099-12-03", 10));
    expect(await screen.findByText("REAL")).toBeTruthy();
    expect(screen.queryByText(/Not connected, log in/)).toBeNull();
  });
});
