// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as fno from "../api/fno";
import type { ChainRow, OptionChain as ChainData } from "../api/types";
import { OptionChain } from "./OptionChain";

vi.mock("../api/fno", () => ({ getLiveChain: vi.fn(), getSyntheticChain: vi.fn(), listLiveExpiries: vi.fn(), listSyntheticExpiries: vi.fn() }));

const row = (strike: string, right: "CE" | "PE"): ChainRow => ({
  symbol: `NIFTY-${strike}-${right}`, right, strike, premium: "101.256", bid: null, ask: null, oi: "125000", iv: "0.2034",
  delta: right === "CE" ? "0.5123" : "-0.4877", gamma: "0.000123", theta: "-3.2", vega: "11.1",
});
const chain: ChainData = {
  underlying: "NIFTY", expiry: "2026-12-03", as_of: "2026-11-27", spot: "24012.50", strike_step: "100", atm_strike: "24000",
  data_source: "synthetic", iv_source: "assumed", rates_status: "RATES_TO_REVIEW", caveat: "Placeholder volatility.",
  rows: ["23900", "24000", "24100"].flatMap((s) => [row(s, "CE"), row(s, "PE")]),
};

beforeEach(() => {
  vi.mocked(fno.listSyntheticExpiries).mockResolvedValue({ underlying: "NIFTY", expiries: ["2026-12-03", "2026-12-10"] });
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
    expect(within(drawer).getByText("NIFTY 2026-12-03 24,000")).toBeTruthy();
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

  it("polls live mode every 3 s and never the as-of snapshot", async () => {
    const spy = vi.spyOn(window, "setInterval");
    vi.mocked(fno.listLiveExpiries).mockResolvedValue({ underlying: "NIFTY", expiries: ["2026-12-03"] });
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
});
