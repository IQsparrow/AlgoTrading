// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { FlowBar, MarketDepth, OrderFlow, TickRecordings } from "../api/market";
import type { Instrument } from "../api/types";
import { FLOW_INSTRUMENT_KEY, MarketFlow } from "./MarketFlow";

const api = vi.hoisted(() => ({
  getDepth: vi.fn(),
  getInstrument: vi.fn(),
  getOrderFlow: vi.fn(),
  getTickRecordings: vi.fn(),
  startTickRecording: vi.fn(),
  stopTickRecording: vi.fn(),
}));
vi.mock("../api/market", () => api);
vi.mock("./InstrumentPicker", () => ({
  InstrumentPicker: ({ onSelect }: { onSelect: (i: Instrument) => void }) => (
    <>
      <button type="button" onClick={() => onSelect(FUTURE)}>pick future</button>
      <button type="button" onClick={() => onSelect(INDEX)}>pick index</button>
    </>
  ),
}));

const FUTURE = { id: "fut-1", symbol: "NIFTY26DECFUT", segment: "FUT" } as Instrument;
const INDEX = { id: "idx-1", symbol: "NIFTY 50", segment: "IDX" } as Instrument;

const DEPTH: MarketDepth = {
  instrument_id: "fut-1", symbol: "NIFTY26DECFUT", state: "live", reason: "", market_open: true, feed_state: "CONNECTED",
  ltp: "24000.05", prev_close: "23900.00", last_qty: "75", volume: "1250000", total_bid_qty: "900", total_ask_qty: "300",
  bids: [{ price: "24000.00", qty: "200", orders: "3" }, { price: "23999.95", qty: "50", orders: null }],
  asks: [{ price: "24000.10", qty: "100", orders: "2" }],
  age_seconds: 0.4,
};
const bar = (time: string, delta: number, cum: number, over: Partial<FlowBar> = {}): FlowBar => ({
  time, open: "24000.00", high: "24010.00", low: "23995.00", close: "24005.00", buy: 140, sell: 140 - delta, volume: 300, delta, cum_delta: cum,
  levels: [{ price: "24005.00", buy: 40, sell: 60 }, { price: "24000.00", buy: 100, sell: 0 }], poc: "24005.00", ...over,
});
const FLOW: OrderFlow = {
  instrument_id: "fut-1", symbol: "NIFTY26DECFUT", recording: true, dates: ["2026-12-28", "2026-12-24"], date: "2026-12-28", bucket: 5, row_size: "5.00",
  summary: { ticks: 5, volume: 12500, buy: 7000, sell: 5000, unknown: 500, delta: 2000, first: "2026-12-28T03:45:00+00:00", last: "2026-12-28T03:56:00+00:00" },
  bars: [bar("2026-12-28T03:45:00+00:00", 80, 80), bar("2026-12-28T03:50:00+00:00", -30, 50, { levels: [{ price: "24010.00", buy: 0, sell: 30 }], poc: "24010.00" })],
  profile: [{ price: "24010.00", buy: 0, sell: 30 }, { price: "24005.00", buy: 40, sell: 60 }],
  tape: [{ time: "2026-12-28T03:56:07+00:00", price: "24010.00", qty: 10, side: "S" }],
};
const NO_FLOW: OrderFlow = { ...FLOW, recording: false, dates: [], date: null, row_size: null, summary: null, bars: [], profile: [], tape: [] };
const recordings = (over: Partial<TickRecordings> = {}): TickRecordings => ({ recordings: [], cap: 10, feed_on: true, feed_reason: "", market_open: true, keep_days: 30, recorder: { not_streaming: 0, last_error: "" }, ...over });
const RECORDED = recordings({
  recordings: [{ instrument_id: "fut-1", symbol: "NIFTY26DECFUT", segment: "FUT", expiry_date: "2026-12-31", has_token: true, since: "2026-12-25T10:00:00+00:00", ticks_today: 1234, last_tick_at: "2026-12-28T03:56:07+00:00" }],
});
const flush = () => act(async () => { await Promise.resolve(); await Promise.resolve(); await Promise.resolve(); });

beforeEach(() => {
  api.getDepth.mockReset().mockResolvedValue(DEPTH);
  api.getOrderFlow.mockReset().mockResolvedValue(FLOW);
  api.getTickRecordings.mockReset().mockResolvedValue(RECORDED);
  api.getInstrument.mockReset().mockResolvedValue(FUTURE);
  api.startTickRecording.mockReset().mockResolvedValue(RECORDED);
  api.stopTickRecording.mockReset().mockResolvedValue(recordings());
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  window.localStorage.clear();
});

async function open(role = "member") {
  render(<MarketFlow role={role} />);
  await flush();
  fireEvent.click(screen.getByRole("button", { name: "pick future" }));
  await flush();
}

describe("Depth and order flow", () => {
  it("says how long trades are kept, and when a recorded instrument is not streaming", async () => {
    api.getTickRecordings.mockResolvedValue(recordings({ recordings: RECORDED.recordings, recorder: { not_streaming: 1, last_error: "OperationalError" } }));
    await open();
    expect(screen.getByText("Recorded trades are kept for 30 days.")).toBeTruthy();
    const alerts = screen.getAllByRole("alert").map((a) => a.textContent);
    expect(alerts.join(" ")).toContain("1 recorded instrument not streaming");
    expect(alerts.join(" ")).toContain("OperationalError");
  });

  it("asks for an instrument first, and explains that an index has no order book", async () => {
    render(<MarketFlow role="member" />);
    await flush();
    expect(screen.getByText(/Choose a future, an option or a stock/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "pick index" }));
    await flush();
    expect(screen.getByText(/An index is not traded/)).toBeTruthy();
    expect(api.getDepth).not.toHaveBeenCalled();
  });

  it("shows the five-level ladder with quantity bars and the buy and sell totals", async () => {
    await open();
    expect(api.getDepth).toHaveBeenCalledWith("fut-1", expect.anything());
    const panel = screen.getByRole("region", { name: "Market depth" });
    expect(within(panel).getByText("Live")).toBeTruthy();
    expect(within(panel).getByText("24,000.05")).toBeTruthy();
    const rows = within(panel).getAllByRole("row");
    expect(rows).toHaveLength(3); // the header and two levels
    const best = within(rows[1]).getAllByRole("cell");
    expect(best.map((c) => c.textContent)).toEqual(["3", "200", "24,000.00", "24,000.10", "100", "2"]);
    expect(best[1].style.getPropertyValue("--share")).toBe("1.000");
    expect(best[4].style.getPropertyValue("--share")).toBe("0.500");
    expect(within(rows[2]).getAllByRole("cell")[3].textContent).toBe("–"); // no second ask
    expect(within(panel).getByRole("img", { name: "Buyers hold 75% of the waiting quantity, sellers 25%" })).toBeTruthy();
    expect(window.localStorage.getItem(FLOW_INSTRUMENT_KEY)).toBe("fut-1");
  });

  it("says why there is no book instead of showing an empty table", async () => {
    api.getDepth.mockResolvedValue({ ...DEPTH, state: "empty", reason: "No order book yet. Waiting for the Flattrade login.", bids: [], asks: [], ltp: null });
    await open();
    const panel = screen.getByRole("region", { name: "Market depth" });
    expect(within(panel).getByText("No book")).toBeTruthy();
    expect(within(panel).getByText("No order book yet. Waiting for the Flattrade login.")).toBeTruthy();
    expect(within(panel).queryByRole("table")).toBeNull();
  });

  it("shows the day's totals, the bars, and the footprint of the bar that is picked", async () => {
    await open();
    expect(api.getOrderFlow).toHaveBeenCalledWith("fut-1", 5, null, expect.anything());
    const panel = screen.getByRole("region", { name: "Order flow" });
    expect(within(panel).getByText("+2,000")).toBeTruthy();
    expect(within(panel).getByText("09:15 to 09:26")).toBeTruthy();
    expect(within(panel).getByRole("img", { name: /2 bars; the running total ends at \+50/ })).toBeTruthy();
    // The newest bar is picked first.
    expect(within(panel).getByRole("region", { name: "Footprint of the 09:20 bar" })).toBeTruthy();
    fireEvent.click(within(panel).getByRole("button", { name: "09:15" }));
    const footprint = within(panel).getByRole("region", { name: "Footprint of the 09:15 bar" });
    const top = within(within(footprint).getAllByRole("row")[1]).getAllByRole("cell");
    expect(top.map((c) => c.textContent)).toEqual(["60", "24,005.00 POC", "40"]);
    expect(within(within(panel).getByRole("region", { name: "Latest prints" })).getByText("Sell")).toBeTruthy();
    expect(within(panel).getByText(/Buy and sell are estimates/)).toBeTruthy();
    fireEvent.change(within(panel).getByLabelText("Bar"), { target: { value: "15" } });
    await flush();
    expect(api.getOrderFlow).toHaveBeenLastCalledWith("fut-1", 15, null, expect.anything());
    fireEvent.change(within(panel).getByLabelText("Day"), { target: { value: "2026-12-24" } });
    await flush();
    expect(api.getOrderFlow).toHaveBeenLastCalledWith("fut-1", 15, "2026-12-24", expect.anything());
  });

  it("lets the owner start and stop a recording; a member only reads", async () => {
    api.getTickRecordings.mockResolvedValue(recordings({ feed_on: false, feed_reason: "The live feed is not started on this server." }));
    api.getOrderFlow.mockResolvedValue(NO_FLOW);
    await open("owner");
    const panel = screen.getByRole("region", { name: "Order flow" });
    expect(within(panel).getByText("No trades are stored for this instrument.")).toBeTruthy();
    expect(screen.getByText("Feed off")).toBeTruthy();
    fireEvent.click(within(panel).getByRole("button", { name: "Record trades" }));
    await flush();
    expect(api.startTickRecording).toHaveBeenCalledWith("fut-1");
    expect(within(panel).getByText(/Recording this instrument's trades\./)).toBeTruthy();
    const list = screen.getByRole("region", { name: "Recorded instruments" });
    expect(within(list).getByText("1,234")).toBeTruthy();
    fireEvent.click(within(list).getByRole("button", { name: "Stop recording NIFTY26DECFUT" }));
    await flush();
    expect(api.stopTickRecording).toHaveBeenCalledWith("fut-1");
    expect(within(list).getByText(/Nothing is recorded yet/)).toBeTruthy();
    cleanup();
    await open("member");
    expect(screen.queryByRole("button", { name: "Record trades" })).toBeNull();
    expect(screen.queryByRole("button", { name: /Stop recording/ })).toBeNull();
  });

  it("opens the instrument it showed last time", async () => {
    window.localStorage.setItem(FLOW_INSTRUMENT_KEY, "fut-1");
    render(<MarketFlow role="member" />);
    await flush();
    expect(api.getInstrument).toHaveBeenCalledWith("fut-1");
    expect(screen.getByRole("region", { name: "Market depth" })).toBeTruthy();
  });
});
