// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "../../api/orderflowRecording";
import type { DataHealth, Recording, Recordings } from "../../api/orderflowRecording";
import { DataHealthTab } from "./DataHealthTab";

vi.mock("../../api/orderflowRecording", () => ({ getDataHealth: vi.fn(), getRecordings: vi.fn(), switchRecording: vi.fn(), pinRecording: vi.fn(), getRecordingFaults: vi.fn() }));

const old: Recording = {
  id: "a", instrument_id: "binance_usdm:XAUUSDT", source: "binance_usdm", simulated: false, status: "interrupted", started_at: "2026-12-24T04:30:00.000+00:00", ended_at: "2026-12-24T06:30:00.000+00:00",
  end_reason: "the server stopped without closing the recording", pinned: false, files: 6, file_bytes: 12_500_000, events: 90_000, minutes: 120, trades: 4567, book_seconds: 7100, faults: 1,
};
const off: Recordings = { on: false, current: null, recordings: [old] };
const current = { session_id: "b", status: "recording" as const, started_at: "2026-12-25T04:30:00.000+00:00", end_reason: "", rows: { depth: 123_456, snapshot: 2, trade: 789 }, waiting: 0, waiting_limit: 200_000, stored_minutes: 3, last_write_at: "2026-12-25T04:35:05.000+00:00", error: "" };
const health: DataHealth = {
  feed: { running: false, status: "STOPPED", reason: "", health: null }, recording: { on: false, current: null },
  disk: { free_bytes: 22e9, warn_below_bytes: 10e9, stop_below_bytes: 5e9, state: "ok" }, stored: { files: 6, file_bytes: 12_500_000, database_bytes: 3_400_000 }, keep_days: { raw: 14, heatmap: 7, totals: 365 },
};

afterEach(cleanup);
beforeEach(() => {
  vi.mocked(api.getDataHealth).mockReset().mockResolvedValue(health);
  vi.mocked(api.getRecordings).mockReset().mockResolvedValue(off);
  vi.mocked(api.switchRecording).mockReset().mockResolvedValue({ ...off, on: true });
  vi.mocked(api.pinRecording).mockReset().mockResolvedValue({ id: "a", pinned: true });
  vi.mocked(api.getRecordingFaults).mockReset().mockResolvedValue([
    { number: 0, kind: "not_recorded", detail: "Nothing was recorded: the server was stopped", state: "lost", started_at: "2026-12-24T03:30:00.000+00:00", ended_at: "2026-12-24T04:30:00.000+00:00", seconds: 3600, from_id: null, to_id: null, repeats: 0 },
  ]);
});

describe("Data health", () => {
  it("shows what is stored, the disk and how long things are kept", async () => {
    render(<DataHealthTab owner />);
    expect(await screen.findByText("22.00 GB")).toBeTruthy();
    expect(screen.getByText("12.5 MB in 6")).toBeTruthy();
    expect(screen.getByText(/Nothing is stored while this is off. Raw events are kept 14 days, the heatmap by the second 7 days, minutes 365 days/)).toBeTruthy();
    const table = within(screen.getByRole("table", { name: "Recordings" }));
    expect(table.getByText("Interrupted")).toBeTruthy();
    expect(table.getByText("4,567")).toBeTruthy();
    expect(table.getByText("Thu 24 Dec, 10:00")).toBeTruthy();
  });

  it("switches the recording on and shows that it waits for the feed", async () => {
    render(<DataHealthTab owner />);
    const button = await screen.findByRole("button", { name: "Switch on" });
    vi.mocked(api.getRecordings).mockResolvedValue({ ...off, on: true });
    fireEvent.click(button);
    expect(await screen.findByText("Waiting for the feed")).toBeTruthy();
    expect(api.switchRecording).toHaveBeenCalledWith(true);
    fireEvent.click(screen.getByRole("button", { name: "Switch off" }));
    await waitFor(() => expect(api.switchRecording).toHaveBeenLastCalledWith(false));
  });

  it("shows the running recording, and that the database is away", async () => {
    vi.mocked(api.getRecordings).mockResolvedValue({ on: true, current: { ...current, error: "the database did not answer (OperationalError)" }, recordings: [] });
    render(<DataHealthTab owner />);
    expect(await screen.findByText("Recording", { selector: ".status-pill" })).toBeTruthy();
    expect(screen.getByText("1,23,456")).toBeTruthy();
    expect(screen.getByText("10:05:05")).toBeTruthy();
    expect(screen.getByRole("alert").textContent).toContain("Minutes wait in memory: the database did not answer");
  });

  it("says why a recording failed and offers to record again", async () => {
    vi.mocked(api.getRecordings).mockResolvedValue({ on: true, current: { ...current, status: "failed", end_reason: "only 4.9 GB of disk space is left" }, recordings: [] });
    vi.mocked(api.getDataHealth).mockResolvedValue({ ...health, disk: { ...health.disk, free_bytes: 4.9e9, state: "stop" } });
    vi.mocked(api.switchRecording).mockRejectedValue(new Error("only 4.9 GB of disk space is left; recording needs 5 GB"));
    render(<DataHealthTab owner />);
    expect(await screen.findByText("The recording ended: only 4.9 GB of disk space is left. The live screens go on.")).toBeTruthy();
    expect(screen.getByText(/Nothing is recorded below 5.00 GB/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Record again" }));
    expect(await screen.findByText(/recording needs 5 GB/)).toBeTruthy();
  });

  it("opens the faults of a recording and pins it", async () => {
    render(<DataHealthTab owner />);
    fireEvent.click(await screen.findByRole("button", { name: /Faults of the recording from/ }));
    expect(await screen.findByText("Nothing was recorded: the server was stopped")).toBeTruthy();
    expect(screen.getByText("3,600")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /^Pin the recording/ }));
    await waitFor(() => expect(api.pinRecording).toHaveBeenCalledWith("a", true));
  });

  it("gives a member no switch and no pin", async () => {
    render(<DataHealthTab owner={false} />);
    await screen.findByText("22.00 GB");
    expect(screen.queryByRole("button", { name: /Switch on|Pin the/ })).toBeNull();
  });

  it("says when the server cannot be read, instead of showing nothing", async () => {
    vi.mocked(api.getDataHealth).mockRejectedValue(new Error("no answer"));
    render(<DataHealthTab owner />);
    expect((await screen.findByRole("alert")).textContent).toContain("Could not read the recordings");
  });
});
