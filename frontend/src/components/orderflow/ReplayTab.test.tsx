// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/client";
import * as feedApi from "../../api/orderflowFeed";
import * as api from "../../api/orderflowReplay";
import type { ReplayDay, ReplayState } from "../../api/orderflowReplay";
import { openDom, openFootprint, openHeatmap } from "../../api/orderflowSocket";
import { OrderFlowPanel } from "./OrderFlowPanel";

vi.mock("../../api/orderflowSocket", () => ({ openHeatmap: vi.fn(), openFootprint: vi.fn(), openDom: vi.fn() }));
vi.mock("../../api/orderflowFeed", async (original) => ({ ...(await original<typeof import("../../api/orderflowFeed")>()), getOrderFlowFeed: vi.fn(), getOrderFlowInstruments: vi.fn(), getDelta: vi.fn(), getLargeTrades: vi.fn() }));
vi.mock("../../api/orderflowReplay", async (original) => ({ ...(await original<typeof import("../../api/orderflowReplay")>()), getReplayDays: vi.fn(), openReplay: vi.fn(), getReplay: vi.fn(), changeReplay: vi.fn(), closeReplay: vi.fn() }));

const gold = {
  instrument_id: "binance_usdm:XAUUSDT", symbol: "XAUUSDT", venue: "binance_usdm", base_asset: "XAU", quote_asset: "USDT", tick_size: "0.01", step_size: "0.001", simulated: false,
} as ReplayState["instrument"];
const day: ReplayDay = {
  day: "2026-12-25", instrument_id: gold.instrument_id, symbol: "XAUUSDT", source: "binance_usdm", simulated: false,
  from: "2026-12-25T10:00:00.000+00:00", to: "2026-12-25T14:00:00.000+00:00",
  recorded: [["2026-12-25T10:00:00.000+00:00", "2026-12-25T11:00:00.000+00:00"], ["2026-12-25T12:00:00.000+00:00", "2026-12-25T14:00:00.000+00:00"]],
};
const mock: ReplayDay = { ...day, day: "2026-12-24", instrument_id: "mock:XAUUSDT-MOCK", symbol: "XAUUSDT-MOCK", simulated: true, from: "2026-12-24T10:00:00.000+00:00", to: "2026-12-24T10:05:00.000+00:00", recorded: [] };
const opened: ReplayState = {
  id: "r1", instrument: gold, from: day.from, to: day.to, at: "2026-12-25T10:10:00.000+00:00", status: "VALID", reason: "", playing: false, speed: 1, loading: false, ended: false, error: "", skipped: null,
};
const change = (more: Partial<ReplayState>) => vi.mocked(api.changeReplay).mockResolvedValueOnce({ ...opened, ...more });

beforeEach(() => {
  for (const fn of [openHeatmap, openFootprint, openDom]) vi.mocked(fn).mockReset().mockReturnValue(vi.fn());
  vi.mocked(feedApi.getOrderFlowFeed).mockReset();
  vi.mocked(feedApi.getDelta).mockReset().mockReturnValue(new Promise(() => undefined));
  vi.mocked(feedApi.getLargeTrades).mockReset().mockReturnValue(new Promise(() => undefined));
  vi.mocked(api.getReplayDays).mockReset().mockResolvedValue([day, mock]);
  vi.mocked(api.openReplay).mockReset().mockResolvedValue(opened);
  vi.mocked(api.getReplay).mockReset().mockResolvedValue(opened);
  vi.mocked(api.changeReplay).mockReset().mockResolvedValue(opened);
  vi.mocked(api.closeReplay).mockReset().mockResolvedValue({ closed: true });
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null);
});
afterEach(() => { cleanup(); vi.useRealTimers(); vi.restoreAllMocks(); });

async function start() {
  const view = render(<OrderFlowPanel role="member" tab="replay" />);
  fireEvent.click(await screen.findByRole("button", { name: "Open" }));
  await screen.findByText("REPLAY");
  return view;
}

describe("Replay tab", () => {
  it("opens the newest day a little after its start, clearly marked, and never asks the live feed", async () => {
    await start();
    expect(api.openReplay).toHaveBeenCalledWith(day, "2026-12-25T10:10:00.000Z");
    expect(screen.getByText(/, 15:40:00 IST$/)).toBeTruthy();
    expect(screen.queryByText("SYNTHETIC")).toBeNull();
    expect(feedApi.getOrderFlowFeed).not.toHaveBeenCalled();
    expect(screen.queryByRole("button", { name: "Start" })).toBeNull();
  });

  it("opens the moment another tab asked for, once, or says that it is not recorded", async () => {
    const used = vi.fn();
    const at = "2026-12-24T10:03:01.500+00:00";
    const { unmount } = render(<OrderFlowPanel role="member" tab="replay" moment={{ instrumentId: mock.instrument_id, at }} onMomentUsed={used} />);
    await screen.findByText("REPLAY");
    expect(api.openReplay).toHaveBeenCalledTimes(1);
    expect(api.openReplay).toHaveBeenCalledWith(mock, new Date(at).toISOString());
    expect(used).toHaveBeenCalledTimes(1);
    unmount();
    render(<OrderFlowPanel role="member" tab="replay" moment={{ instrumentId: gold.instrument_id, at: "2026-12-26T10:00:00.000+00:00" }} />);
    expect(await screen.findByText(/not among the finished recordings/)).toBeTruthy();
    expect(api.openReplay).toHaveBeenCalledTimes(1);
  });

  it("gives every view the replay, so none of them can show live data", async () => {
    await start();
    expect(vi.mocked(openHeatmap).mock.calls.map((c) => c[4])).toEqual(["r1"]);
    const views = within(screen.getByRole("tablist", { name: "Replay view" }));
    fireEvent.click(views.getByRole("tab", { name: "Footprint" }));
    fireEvent.click(views.getByRole("tab", { name: "DOM" }));
    fireEvent.click(views.getByRole("tab", { name: "Delta and CVD" }));
    expect(vi.mocked(openFootprint).mock.calls.map((c) => c[4])).toEqual(["r1"]);
    expect(vi.mocked(openDom).mock.calls.map((c) => c[4])).toEqual(["r1"]);
    expect(vi.mocked(feedApi.getDelta).mock.calls.map((c) => c[3])).toEqual(["r1"]);
    expect(vi.mocked(feedApi.getLargeTrades).mock.calls.map((c) => c[2])).toEqual(["r1"]);
  });

  it("plays, pauses, changes the speed and jumps", async () => {
    await start();
    change({ playing: true });
    fireEvent.click(screen.getByRole("button", { name: "Play" }));
    expect(await screen.findByRole("button", { name: "Pause replay" })).toBeTruthy();
    change({ playing: true, speed: 30 });
    fireEvent.change(screen.getByLabelText("Speed"), { target: { value: "30" } });
    await waitFor(() => expect((screen.getByLabelText("Speed") as HTMLSelectElement).value).toBe("30"));
    change({ at: "2026-12-25T10:11:00.000+00:00" });
    fireEvent.click(screen.getByRole("button", { name: "Forward one minute" }));
    expect(await screen.findByText(/, 15:41:00 IST$/)).toBeTruthy();
    expect(vi.mocked(api.changeReplay).mock.calls).toEqual([["r1", { playing: true }], ["r1", { speed: 30 }], ["r1", { at: "2026-12-25T10:11:00.000Z" }]]);
  });

  it("sends one jump for a slider that is still moving, and shows its time at once", async () => {
    await start();
    change({ at: "2026-12-25T13:00:00.000+00:00" });
    const slider = screen.getByLabelText("Moment of the day");
    for (const at of ["2026-12-25T11:00:00Z", "2026-12-25T12:00:00Z", "2026-12-25T13:00:00Z"]) fireEvent.change(slider, { target: { value: String(Date.parse(at)) } });
    expect(screen.getByText(/, 18:30:00 IST$/)).toBeTruthy();
    await waitFor(() => expect(api.changeReplay).toHaveBeenCalledTimes(1));
    expect(api.changeReplay).toHaveBeenCalledWith("r1", { at: "2026-12-25T13:00:00.000Z" });
  });

  it("says what is missing, what was jumped over and when the day ends", async () => {
    vi.mocked(api.openReplay).mockResolvedValue({ ...opened, status: "DISCONNECTED", reason: "Not recorded: the server was stopped", skipped: ["2026-12-25T11:00:00.000+00:00", "2026-12-25T12:00:00.000+00:00"] });
    await start();
    expect(screen.getByText("No data at this time")).toBeTruthy();
    expect(screen.getByText("Not recorded: the server was stopped")).toBeTruthy();
    expect(screen.getByText("Jumped from 16:30:00 to 17:30:00 IST: nothing was recorded in between.")).toBeTruthy();
    vi.mocked(api.openReplay).mockResolvedValue({ ...opened, id: "r2", ended: true });
    fireEvent.click(screen.getByRole("button", { name: "Open" }));
    expect(await screen.findByText("This is the end of the recorded time.")).toBeTruthy();
    expect((screen.getByRole("button", { name: "Play" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("marks simulated data, and starts a short recording inside its time", async () => {
    vi.mocked(api.openReplay).mockResolvedValue({ ...opened, instrument: { ...gold, simulated: true } });
    render(<OrderFlowPanel role="member" tab="replay" />);
    fireEvent.change(await screen.findByLabelText("Day (IST)"), { target: { value: "2026-12-24 mock:XAUUSDT-MOCK" } });
    fireEvent.click(screen.getByRole("button", { name: "Open" }));
    expect(await screen.findByText("SYNTHETIC")).toBeTruthy();
    expect(api.openReplay).toHaveBeenCalledWith(mock, "2026-12-24T10:05:00.000Z");
  });

  it("closes the replay when the tab is left, and says so when the server closed it", async () => {
    const { unmount } = await start();
    unmount();
    expect(api.closeReplay).toHaveBeenCalledWith("r1");

    await start();
    vi.mocked(api.changeReplay).mockRejectedValueOnce(new ApiError(404, "not_found", "this replay is closed"));
    fireEvent.click(screen.getByRole("button", { name: "Play" }));
    expect(await screen.findByText(/This replay is closed: nobody used it/)).toBeTruthy();
    expect(screen.queryByText("REPLAY")).toBeNull();
  });

  it("does not let an older poll undo a button", async () => {
    vi.useFakeTimers();
    let answer: (state: ReplayState) => void = () => undefined;
    vi.mocked(api.getReplay).mockReturnValueOnce(new Promise((resolve) => { answer = resolve; }));
    render(<OrderFlowPanel role="member" tab="replay" />);
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    fireEvent.click(screen.getByRole("button", { name: "Open" }));
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    await act(async () => { await vi.advanceTimersByTimeAsync(1000); });
    expect(api.getReplay).toHaveBeenCalledTimes(1);
    change({ playing: true });
    fireEvent.click(screen.getByRole("button", { name: "Play" }));
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    await act(async () => { answer(opened); await vi.advanceTimersByTimeAsync(0); });
    expect(screen.getByRole("button", { name: "Pause replay" })).toBeTruthy();
  });

  it("explains an empty list", async () => {
    vi.mocked(api.getReplayDays).mockResolvedValue([]);
    render(<OrderFlowPanel role="member" tab="replay" />);
    expect(await screen.findByText(/No recording is finished yet/)).toBeTruthy();
  });
});
