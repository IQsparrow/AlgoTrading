// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { getIndicators, getVolumeProfile, type FeedInstrument, type FlowIndicatorBar, type FlowIndicators, type FlowProfile } from "../../api/orderflowFeed";
import { ProfileTab } from "./ProfileTab";

vi.mock("../../api/orderflowFeed", async (original) => ({ ...(await original<typeof import("../../api/orderflowFeed")>()), getIndicators: vi.fn(), getVolumeProfile: vi.fn() }));

type Handler = (value: unknown) => void;
const chart = vi.hoisted(() => ({ range: [] as Handler[], click: [] as Handler[], hover: [] as Handler[], data: {} as Record<string, { time: number; value?: number }[]>, lines: [] as { title: string; price: number }[] }));
vi.mock("lightweight-charts", () => {
  let made = 0;
  const series = (kind: string) => {
    const name = kind === "line" ? ["poc", "vwap", "anchored"][made++ % 3] : kind;
    return {
      setData: (data: never[]) => { chart.data[name] = data; }, applyOptions: () => undefined, attachPrimitive: () => undefined,
      createPriceLine: (line: { title: string; price: number }) => { chart.lines.push(line); return line; }, removePriceLine: (line: { title: string; price: number }) => { chart.lines.splice(chart.lines.indexOf(line), 1); },
    };
  };
  return {
    createChart: () => ({
      addLineSeries: () => series("line"), addCandlestickSeries: () => series("candles"), applyOptions: () => undefined, remove: () => undefined,
      subscribeCrosshairMove: (f: Handler) => chart.hover.push(f), subscribeClick: (f: Handler) => chart.click.push(f),
      timeScale: () => ({ subscribeVisibleLogicalRangeChange: (f: Handler) => chart.range.push(f), getVisibleLogicalRange: () => ({ from: 0, to: 2 }), setVisibleLogicalRange: () => undefined }),
    }),
    CrosshairMode: { Normal: 0 }, LineStyle: { Dotted: 1, Dashed: 2 }, LineType: { WithSteps: 1 },
  };
});

const gold = { instrument_id: "binance_usdm:XAUUSDT", symbol: "XAUUSDT", venue: "binance_usdm", base_asset: "XAU", quote_asset: "USDT", tick_size: "0.01", step_size: "0.001", simulated: false } as FeedInstrument;
const bar = (minute: number, more: Partial<FlowIndicatorBar> = {}): FlowIndicatorBar => ({
  time: `2026-12-25T10:0${minute}:00.000+00:00`, open: "3646.00", high: "3646.50", low: "3645.90", close: "3646.20", volume: "3.000", complete: true, forming: false,
  vwap: "3646.1234", poc: "3646.10", session_complete: true, anchored: null, anchored_complete: false, ...more,
});
const series: FlowIndicators = { interval: "1m", row: "0.10", anchor: null, bars: [bar(0), bar(1, { open: null, high: null, low: null, close: null, volume: "0.000" }), bar(2), bar(3, { forming: true, vwap: "3646.2000" })] };
const profile: FlowProfile = {
  from: "2026-12-25T00:00:00.000+00:00", to: "2026-12-25T10:03:20.000+00:00", row: "0.10", complete: true, volume: "10.000", buy: "6.000", sell: "4.000", trades: 1234, high: "3646.50", low: "3645.90", close: "3646.20",
  vwap: "3646.1500", poc: "3646.10", value_percent: 70, val: "3646.00", vah: "3646.19",
  rows: [{ price: "3645.90", buy: "1.000", sell: "1.000" }, { price: "3646.00", buy: "1.000", sell: "2.000" }, { price: "3646.10", buy: "4.000", sell: "1.000" }],
};

beforeEach(() => {
  for (const list of [chart.range, chart.click, chart.hover, chart.lines]) list.length = 0;
  vi.stubGlobal("ResizeObserver", class { observe() { return; } disconnect() { return; } });
  vi.mocked(getIndicators).mockReset().mockResolvedValue(series);
  vi.mocked(getVolumeProfile).mockReset().mockResolvedValue(profile);
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const last = <T,>(list: T[]) => list[list.length - 1];
const asked = () => last(vi.mocked(getVolumeProfile).mock.calls)[1];

describe("Volume profile tab", () => {
  it("shows today's POC, value area and VWAP, and lists the rows", async () => {
    render(<ProfileTab instrument={gold} />);
    const card = async (name: string) => (await screen.findByRole("region", { name })).textContent;
    await screen.findByText("3,646.10", { selector: ".ui-kpi-value" });
    expect(await card("POC")).toContain("to 3,646.19, 0.10 below the last price");
    expect(await card("Value area high")).toContain("3,646.19");
    expect(await card("Value area low")).toContain("0.20 below the last price");
    expect(asked()).toEqual({ row: 10, from: null, to: null });
    const rows = within(screen.getByRole("region", { name: "Volume of each price row" })).getAllByRole("row").slice(1).map((r) => [...r.querySelectorAll("td")].map((c) => c.textContent));
    expect(rows).toEqual([
      ["3,646.10 to 3,646.19", "5", "50.0%", "+3.000", "POC"],
      ["3,646.00 to 3,646.09", "3", "30.0%", "−1.000", "Value area"],
      ["3,645.90 to 3,645.99", "2", "20.0%", "0.000", "–"],
    ]);
    expect(screen.queryByText(/This profile is partial/)).toBeNull();
    expect(chart.lines.map((l) => l.title)).toEqual(["VAH", "POC", "VAL"]);
    expect(chart.data.vwap.map((p) => p.value)).toEqual([3646.1234, 3646.1234, 3646.1234, 3646.2]);
    expect(chart.data.candles[1]).toEqual({ time: Date.parse(series.bars[1].time) / 1000 }); // a quiet minute has no candle
  });

  it("counts what is on screen, once the chart rests", async () => {
    render(<ProfileTab instrument={gold} />);
    await screen.findByText(/VWAP 3,646\.20/);
    fireEvent.change(screen.getByLabelText("Profile of"), { target: { value: "visible" } });
    act(() => { last(chart.range)({ from: 0, to: 3 }); last(chart.range)({ from: 0.4, to: 2.2 }); });
    await waitFor(() => expect(asked()).toEqual({ row: 10, from: series.bars[1].time, to: "2026-12-25T10:03:00.000Z" }));
    act(() => last(chart.range)({ from: 0.4, to: 12 }));
    await waitFor(() => expect(asked()).toEqual({ row: 10, from: series.bars[1].time, to: null }));
  });

  it("takes a fixed range in Indian time, first the last hour", async () => {
    render(<ProfileTab instrument={gold} />);
    await screen.findByText(/POC so far/);
    fireEvent.change(screen.getByLabelText("Profile of"), { target: { value: "fixed" } });
    expect((screen.getByLabelText("From (IST)") as HTMLInputElement).value).toBe("2026-12-25T14:33");
    fireEvent.change(screen.getByLabelText("From (IST)"), { target: { value: "2026-12-25T15:00" } });
    await waitFor(() => expect(asked()).toEqual({ row: 10, from: "2026-12-25T09:30:00.000Z", to: "2026-12-25T10:03:00.000Z" }));
    fireEvent.change(screen.getByLabelText("From (IST)"), { target: { value: "" } });
    expect(screen.getByText("Choose when the profile begins.")).toBeTruthy();
  });

  it("anchors the VWAP at the bar that is pressed, and removes it again", async () => {
    render(<ProfileTab instrument={gold} />);
    await screen.findByText(/POC so far/);
    vi.mocked(getIndicators).mockResolvedValue({ ...series, anchor: series.bars[2].time, bars: series.bars.map((b, i) => (i < 2 ? b : { ...b, anchored: "3646.3000", anchored_complete: true })) });
    act(() => last(chart.click)({ time: Date.parse(series.bars[2].time) / 1000 }));
    expect(await screen.findByText("Anchored VWAP 3,646.30")).toBeTruthy();
    expect(last(vi.mocked(getIndicators).mock.calls)[1]).toEqual({ interval: "1m", row: 10, anchor: "2026-12-25T10:02:00.000Z" });
    fireEvent.click(screen.getByRole("button", { name: "Remove anchor" }));
    await waitFor(() => expect(last(vi.mocked(getIndicators).mock.calls)[1].anchor).toBeNull());
  });

  it("reads the bar under the pointer", async () => {
    render(<ProfileTab instrument={gold} />);
    await screen.findByText(/VWAP 3,646\.20/);
    act(() => last(chart.hover)({ time: Date.parse(series.bars[0].time) / 1000 }));
    expect(screen.getByText("Fri 25 Dec, 15:30 IST")).toBeTruthy();
    expect(screen.getByText("VWAP 3,646.12")).toBeTruthy();
  });

  it("says what is partial, and shows no old figures after an error", async () => {
    vi.mocked(getVolumeProfile).mockResolvedValue({ ...profile, complete: false });
    vi.mocked(getIndicators).mockResolvedValue({ ...series, bars: [bar(0, { complete: false, session_complete: false })] });
    render(<ProfileTab instrument={gold} replay="r1" />);
    expect(await screen.findByText(/This profile is partial: some trades between Fri 25 Dec, 05:30 and 15:33 IST/)).toBeTruthy();
    expect(screen.getByText(/VWAP 3,646\.12 \(partial day\)/)).toBeTruthy();
    expect(last(vi.mocked(getVolumeProfile).mock.calls)[3]).toBe("r1");
    expect(last(vi.mocked(getIndicators).mock.calls)[3]).toBe("r1");
    vi.mocked(getVolumeProfile).mockRejectedValue(new Error("the feed stopped"));
    fireEvent.change(screen.getByLabelText("Price row"), { target: { value: "100" } });
    expect(await screen.findByText("Could not read the profile: the feed stopped")).toBeTruthy();
    expect(screen.queryByRole("region", { name: "Rows of the profile" })).toBeNull();
  });
});
