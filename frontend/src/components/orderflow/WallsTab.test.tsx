// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { FeedInstrument } from "../../api/orderflowFeed";
import { getStructure, getWallAlerts, getWalls, saveWallAlerts, type FlowStructure, type FlowWall, type FlowWalls, type WallAlerts, type WallEvent } from "../../api/orderflowWalls";
import type { FlowMarks } from "../../lib/flowMarks";
import { WallsTab } from "./WallsTab";

vi.mock("../../api/orderflowWalls", () => ({ getWalls: vi.fn(), getStructure: vi.fn(), getWallAlerts: vi.fn(), saveWallAlerts: vi.fn() }));
const chart = vi.hoisted(() => ({ marks: null as FlowMarks | null }));
vi.mock("./WallsChart", () => ({ WallsChart: ({ marks, label }: { marks: FlowMarks; label: string }) => { chart.marks = marks; return <div role="img" aria-label={label} />; } }));

const gold = { instrument_id: "binance_usdm:XAUUSDT", symbol: "XAUUSDT", venue: "binance_usdm", base_asset: "XAU", quote_asset: "USDT", tick_size: "0.01", step_size: "0.001", simulated: false } as FeedInstrument;
const none = { traded: "0.000", withdrawn: "0.000", unexplained: "0.000", added: "0.000", replenished: "0.000" };
const wall = (more: Partial<FlowWall>): FlowWall => ({
  number: 1, side: "BID", price: "3644.00", qty: "245.622", start: "200.000", peak: "245.622", since: "2026-12-25T10:00:00.000+00:00", since_known: false, seconds: 1473, ended: null, end: null,
  ...none, score: 83, score_size: 40, score_time: 30, score_distance: 13, distance: "2.77", moved_from: null, moved_to: null, ...more,
});
const event = (more: Partial<WallEvent>): WallEvent => ({
  number: 1, kind: "WALL_CREATED", at: "2026-12-25T10:00:05.000+00:00", known: "2026-12-25T10:00:06.000+00:00", wall: 1, side: "BID", price: "3646.60", qty: "53.074", before: "53.074", ...none, end: null, from_price: null, ...more,
});
const walls: FlowWalls = {
  usable: true, as_of: "2026-12-25T10:30:00.000+00:00", reach: "5.00", percent: 99, around: { BID: { threshold: "48.141", concentration: "14.1" }, ASK: { threshold: null, concentration: null } },
  walls: [wall({}), wall({ number: 2, side: "ASK", price: "3650.00", qty: "748.072", distance: "3.23", since_known: true }), wall({ number: 3, price: "3646.60", qty: "0.000", peak: "57.643", ended: "2026-12-25T10:20:00.000+00:00", end: "traded", traded: "51.285", withdrawn: "3.902", distance: null }),
    wall({ number: 4, price: "3645.50", ended: "2026-12-25T10:21:00.000+00:00", end: "withdrawn", distance: null, moved_to: "3645.40" })],
  events: [event({ number: 3, kind: "WALL_EXPIRED", qty: "0.000", before: "0.000", end: "traded" }), event({ number: 2, kind: "WALL_REDUCED", qty: "0.000", traded: "51.285", withdrawn: "3.902" }), event({})],
};
const structure: FlowStructure = {
  interval: "1m", bars: [], swings: [], breaks: [], divergences: [], absorptions: [],
  gaps: [{ way: "UP", low: "3646.10", high: "3646.40", at: "2026-12-25T10:10:00.000+00:00", known: "2026-12-25T10:12:00.000+00:00", state: "OPEN", left_low: "3646.10", left_high: "3646.40", touched: null, filled: null, certain: true }],
};
const alerts: WallAlerts = {
  on: false, kinds: ["created", "withdrawn"], min_score: 60, max_ticks: 500, channels: [], throttle_seconds: 300,
  raised: [{ at: "2026-12-25T10:22:00.000+00:00", title: "XAUUSDT: buy wall withdrawn, 3645.50", body: "It fell.", delivery: "no_channel" }],
};

beforeEach(() => {
  vi.mocked(getWalls).mockReset().mockResolvedValue(walls);
  vi.mocked(getStructure).mockReset().mockResolvedValue(structure);
  vi.mocked(getWallAlerts).mockReset().mockResolvedValue(alerts);
  vi.mocked(saveWallAlerts).mockReset().mockImplementation((rules) => Promise.resolve({ ...alerts, ...rules }));
});
afterEach(cleanup);

const cells = (name: string) => within(screen.getByRole("region", { name })).getAllByRole("row").slice(1).map((r) => [...r.querySelectorAll("td")].map((c) => c.textContent));
const last = <T,>(list: T[]) => list[list.length - 1];

describe("Walls and gaps tab", () => {
  it("shows the nearest walls and how much sits at one price", async () => {
    render(<WallsTab instrument={gold} />);
    expect(await screen.findByText("245.622 XAU, 2.77 from the mid")).toBeTruthy();
    expect(screen.getByRole("region", { name: "Nearest sell wall" }).textContent).toContain("3,650.00");
    expect(screen.getByRole("region", { name: "Largest price's share of bids" }).textContent).toContain("14.1%");
    expect(screen.getByRole("region", { name: "Largest price's share of asks" }).textContent).toContain("no proven book");
  });

  it("tells traded from withdrawn, and a wall that was there before from a new one", async () => {
    render(<WallsTab instrument={gold} />);
    await screen.findAllByText("Mostly traded");
    expect(cells("Walls that stand now")[0].slice(0, 4)).toEqual(["3,644.00", "Buy", "245.622", "at least 24 min"]);
    expect(cells("Walls that stand now")[1][3]).toBe("24 min");
    const ended = cells("Walls that ended");
    expect(ended[0]).toEqual(expect.arrayContaining(["3,646.60", "15:50:00", "Mostly traded", "51.285", "3.902"]));
    expect(ended[1]).toContain("Withdrawn, then 3,645.40");
    expect(cells("Latest changes of walls").map((r) => r.slice(1))).toEqual([
      ["Ended", "3,646.60", "0", "Mostly traded"], ["Reduced", "3,646.60", "53.074 → 0", "51.285 traded, 3.902 withdrawn"], ["Appeared", "3,646.60", "53.074", ""],
    ]);
  });

  it("claims nothing about who or what comes next", async () => {
    render(<WallsTab instrument={gold} owner />);
    await screen.findByText(/does not show who placed an order/);
    expect(document.body.textContent).not.toMatch(/institution|spoof|iceberg|smart money|guarantee|prediction/i);
  });

  it("asks again for another score, gap, swing or bar, and hides a layer", async () => {
    render(<WallsTab instrument={gold} replay="r1" />);
    await screen.findByText("3,646.10 to 3,646.40");
    expect(last(vi.mocked(getWalls).mock.calls).slice(0, 2)).toEqual([gold.instrument_id, 0]);
    expect(last(vi.mocked(getWalls).mock.calls)[3]).toBe("r1");
    fireEvent.change(screen.getByLabelText("Wall score from"), { target: { value: "60" } });
    fireEvent.change(screen.getByLabelText("Bar"), { target: { value: "5m" } });
    fireEvent.change(screen.getByLabelText("Smallest price gap"), { target: { value: "20" } });
    fireEvent.change(screen.getByLabelText("Bars around a swing"), { target: { value: "2" } });
    await waitFor(() => expect(last(vi.mocked(getStructure).mock.calls)[1]).toEqual({ interval: "5m", swing: 2, minGap: 20 }));
    expect(last(vi.mocked(getWalls).mock.calls)[1]).toBe(60);
    expect(last(vi.mocked(getStructure).mock.calls)[3]).toBe("r1");
    await waitFor(() => expect(chart.marks?.walls).toHaveLength(4));
    fireEvent.click(screen.getByLabelText("Walls"));
    expect(chart.marks?.walls).toHaveLength(0);
    expect(chart.marks?.gaps).toHaveLength(1);
    expect(screen.queryByRole("region", { name: "Wall alerts" })).toBeNull(); // a replay never alerts
  });

  it("says when the book is not proven, and shows no old walls after an error", async () => {
    vi.mocked(getWalls).mockResolvedValue({ ...walls, usable: false });
    render(<WallsTab instrument={gold} />);
    expect(await screen.findByText(/not proven right now. The walls are as of 16:00:00 IST/)).toBeTruthy();
    vi.mocked(getWalls).mockRejectedValue(new Error("the feed stopped"));
    fireEvent.change(screen.getByLabelText("Wall score from"), { target: { value: "40" } });
    expect(await screen.findByText("Could not read the walls: the feed stopped")).toBeTruthy();
    expect(screen.getByText("No wall stands near the price.")).toBeTruthy();
  });
});

describe("Wall alerts", () => {
  it("lets the owner choose and save", async () => {
    render(<WallsTab instrument={gold} owner />);
    const save = await screen.findByRole("button", { name: "Save alerts" });
    expect(save).toHaveProperty("disabled", true);
    fireEvent.click(screen.getByLabelText("Moved to another price"));
    fireEvent.click(screen.getByLabelText("A wall appeared"));
    fireEvent.change(screen.getByLabelText("Up to this far from the price"), { target: { value: "100" } });
    fireEvent.click(screen.getByLabelText("Alerts on"));
    fireEvent.click(save);
    await waitFor(() => expect(saveWallAlerts).toHaveBeenCalledWith({ on: true, kinds: ["withdrawn", "migrated"], min_score: 60, max_ticks: 100 }));
    expect(await within(screen.getByRole("region", { name: "Wall alerts" })).findByText("On")).toBeTruthy();
  });

  it("shows a member the alerts, but no controls", async () => {
    render(<WallsTab instrument={gold} />);
    expect(await screen.findByText("The owner sets these alerts.")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Save alerts" })).toBeNull();
    expect(screen.getByText("Only listed here")).toBeTruthy();
    expect(screen.getByText(/No message channel is set up/)).toBeTruthy();
  });
});
