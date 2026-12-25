// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "../../api/orderflowFeed";
import type { DeltaSeries, FeedBar, FeedInstrument } from "../../api/orderflowFeed";
import { DeltaTab } from "./DeltaTab";

vi.mock("../../api/orderflowFeed", async (original) => ({ ...(await original<typeof import("../../api/orderflowFeed")>()), getDelta: vi.fn(), getLargeTrades: vi.fn() }));

const gold = { instrument_id: "binance_usdm:XAUUSDT", base_asset: "XAU", quote_asset: "USDT" } as FeedInstrument;
const bar = (minute: number, delta: string, cvd: string, more: Partial<FeedBar> = {}): FeedBar => ({
  time: `2026-12-25T14:0${minute}:00.000+00:00`, open: "3643.00", high: "3644.00", low: "3643.00", close: `364${minute}.00`, buy: "2.000", sell: "1.000", volume: "3.000",
  delta, delta_percent: "33.3", trades: 4, complete: true, forming: false, cvd, cvd_complete: true, ...more,
});
const answer: DeltaSeries = {
  instrument_id: gold.instrument_id, interval: "1m", cvd_reset: "session", window_minutes: null, since: "2026-12-25T14:00:10.000+00:00", missing_trades: 0,
  bars: [bar(0, "1.000", "1.000", { complete: false }), bar(1, "-3.000", "-2.000"), bar(2, "0.500", "-1.500", { forming: true })],
};

afterEach(cleanup);
beforeEach(() => {
  vi.mocked(api.getDelta).mockReset().mockResolvedValue(answer);
  vi.mocked(api.getLargeTrades).mockReset().mockResolvedValue([
    { trade_id: 9, time: "2026-12-25T14:01:05.000+00:00", price: "3643.50", qty: "50.000", side: "BUY", source_event: "aggTrade", threshold: "8.000", value: "182175" },
  ]);
});

describe("Delta and CVD tab", () => {
  it("shows the three plots, the bars and the large trades", async () => {
    render(<DeltaTab instrument={gold} />);
    expect(await screen.findByRole("img", { name: "Price, from 3,640.00 to 3,642.00" })).toBeTruthy();
    expect(screen.getByRole("img", { name: "Delta of each bar, up to 3 XAU. 3 bars." })).toBeTruthy();
    expect(screen.getByRole("img", { name: "CVD, ending at −1.500 XAU" })).toBeTruthy();
    const bars = within(screen.getByRole("region", { name: "Delta and CVD of each bar" }));
    expect(bars.getByText("19:32 now")).toBeTruthy();
    expect(bars.getByText("19:30 partial")).toBeTruthy();
    expect(screen.getByText(/Shaded: trades are missing/)).toBeTruthy();
    const large = within(screen.getByRole("region", { name: "List of large trades" }));
    expect(large.getByText("182,175")).toBeTruthy();
    expect(large.getByText("8.000")).toBeTruthy();
    expect(api.getDelta).toHaveBeenCalledWith(gold.instrument_id, { interval: "1m", cvd: "session", windowMinutes: 60 }, expect.anything(), undefined);
  });

  it("offers only the rolling windows the bar length allows", async () => {
    render(<DeltaTab instrument={gold} />);
    fireEvent.change(await screen.findByLabelText("CVD counts"), { target: { value: "rolling" } });
    const options = () => [...(screen.getByLabelText("Over the last") as HTMLSelectElement).options].map((o) => o.text);
    expect(options()).toEqual(["5 minutes", "15 minutes", "30 minutes", "1 hour", "4 hours", "24 hours"]);
    fireEvent.change(screen.getByLabelText("Over the last"), { target: { value: "1440" } });
    fireEvent.change(screen.getByLabelText("Bar"), { target: { value: "5s" } });
    expect(options()).toEqual(["5 minutes", "15 minutes", "30 minutes", "1 hour"]);
    await waitFor(() => expect(api.getDelta).toHaveBeenLastCalledWith(gold.instrument_id, { interval: "5s", cvd: "rolling", windowMinutes: 60 }, expect.anything(), undefined));
  });

  it("says when the CVD is partial, and why", async () => {
    const bars = answer.bars.map((b) => ({ ...b, cvd_complete: false }));
    vi.mocked(api.getDelta).mockResolvedValue({ ...answer, bars });
    render(<DeltaTab instrument={gold} />);
    expect(await screen.findByText(/the feed began at 19:30:10 IST, after the time the CVD counts from/)).toBeTruthy();
    cleanup();
    vi.mocked(api.getDelta).mockResolvedValue({ ...answer, bars, missing_trades: 4 });
    render(<DeltaTab instrument={gold} />);
    expect(await screen.findByText("This CVD misses trades that never arrived.")).toBeTruthy();
  });

  it("reads out the bar under the pointer", async () => {
    render(<DeltaTab instrument={gold} />);
    const plots = (await screen.findByRole("img", { name: /^Price/ })).closest(".of-plots") as HTMLElement;
    vi.spyOn(plots, "getBoundingClientRect").mockReturnValue({ left: 0, width: 400 } as DOMRect);
    const readout = document.querySelector(".of-readout") as HTMLElement;
    expect(readout.textContent).toContain("19:32 IST, forming");
    fireEvent(plots, new MouseEvent("pointermove", { bubbles: true, clientX: 15 }));
    expect(readout.textContent).toContain("19:31 IST");
    expect(readout.textContent).toContain("Delta −3.000");
  });

  it("clears the figures when the server stops answering, and says when there is nothing yet", async () => {
    vi.mocked(api.getDelta).mockRejectedValue(new Error("offline"));
    render(<DeltaTab instrument={gold} />);
    expect((await screen.findByRole("alert")).textContent).toContain("Could not read delta and CVD");
    cleanup();
    vi.mocked(api.getDelta).mockResolvedValue({ ...answer, bars: [] });
    render(<DeltaTab instrument={gold} />);
    expect(await screen.findByText("No trade has arrived yet.")).toBeTruthy();
  });
});
