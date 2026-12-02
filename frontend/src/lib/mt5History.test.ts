import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../api/client";
import * as api from "../api/mt5";
import type { Mt5HistoryRequest } from "../api/mt5";
import { Cancelled, progressNote, runHistoryRequest, timing, type Progress } from "./mt5History";

vi.mock("../api/mt5", () => ({ createMt5HistoryRequest: vi.fn(), listMt5HistoryRequests: vi.fn() }));

const body = { symbol: "XAUUSD.m", timeframe: "M5" as const, from: "2026-11-24T00:00:00Z", to: "2026-12-01T00:00:00Z" };
const request = (over: Partial<Mt5HistoryRequest> = {}): Mt5HistoryRequest => ({
  id: "r1", symbol: "XAUUSD.m", timeframe: "M5", from: body.from, to: body.to, status: "queued", chunks_received: 0, bars_received: 0, bars_stored: 0, error: "",
  created_at: "2026-12-02T10:00:00+00:00", updated_at: "2026-12-02T10:00:00+00:00", ...over,
});
const busy = () => new ApiError(409, "MT5_HISTORY_BUSY", "another history request is still running on this connection");
const old = { ...timing };

beforeEach(() => { timing.poll = 2; timing.busyWait = 2; timing.giveUp = 20; });
afterEach(() => { Object.assign(timing, old); vi.resetAllMocks(); });

describe("history request flow", () => {
  it("creates the request, reports progress and returns when it is done", async () => {
    vi.mocked(api.createMt5HistoryRequest).mockResolvedValue(request());
    vi.mocked(api.listMt5HistoryRequests)
      .mockResolvedValueOnce({ items: [request({ status: "running", bars_received: 1000, chunks_received: 1 })] })
      .mockResolvedValue({ items: [request({ status: "done", bars_received: 1324, bars_stored: 1324, chunks_received: 2 })] });
    const seen: Progress[] = [];
    const done = await runHistoryRequest("c1", body, { cancelled: false }, (p) => seen.push(p));
    expect(done.bars_stored).toBe(1324);
    expect(api.createMt5HistoryRequest).toHaveBeenCalledWith("c1", body);
    expect(seen.map((p) => p.request?.status ?? "none")).toEqual(["queued", "running", "done"]);
    expect(seen[1].note).toBe("Loading XAUUSD.m M5: 1,000 bars received.");
    expect(seen[2].note).toBe("Loaded 1,324 bars (1,324 new).");
  });

  it("waits its turn while another request runs, then goes on", async () => {
    vi.mocked(api.createMt5HistoryRequest).mockRejectedValueOnce(busy()).mockRejectedValueOnce(busy()).mockResolvedValue(request());
    vi.mocked(api.listMt5HistoryRequests).mockResolvedValue({ items: [request({ status: "done" })] });
    const notes: string[] = [];
    await runHistoryRequest("c1", body, { cancelled: false }, (p) => notes.push(p.note));
    expect(api.createMt5HistoryRequest).toHaveBeenCalledTimes(3);
    expect(notes.filter((n) => n.includes("Another history request")).length).toBe(2);
  });

  it("gives up on a request that stays busy and throws the server's words", async () => {
    vi.mocked(api.createMt5HistoryRequest).mockRejectedValue(busy());
    await expect(runHistoryRequest("c1", body, { cancelled: false }, () => undefined)).rejects.toThrow("another history request is still running");
  });

  it("throws the server's refusal as it is, for example over 200,000 bars", async () => {
    const message = "a request covers at most 200000 bars; ask for a shorter range";
    vi.mocked(api.createMt5HistoryRequest).mockRejectedValue(new ApiError(422, "VALIDATION_ERROR", message));
    await expect(runHistoryRequest("c1", body, { cancelled: false }, () => undefined)).rejects.toThrow(message);
    expect(api.listMt5HistoryRequests).not.toHaveBeenCalled();
  });

  it("throws the bridge's error text when the request fails or expires", async () => {
    vi.mocked(api.createMt5HistoryRequest).mockResolvedValue(request());
    vi.mocked(api.listMt5HistoryRequests).mockResolvedValue({ items: [request({ status: "failed", error: "a bar that is still forming cannot be stored" })] });
    await expect(runHistoryRequest("c1", body, { cancelled: false }, () => undefined)).rejects.toThrow("still forming");
    vi.mocked(api.listMt5HistoryRequests).mockResolvedValue({ items: [request({ status: "expired", error: "" })] });
    await expect(runHistoryRequest("c1", body, { cancelled: false }, () => undefined)).rejects.toThrow("expired");
  });

  it("stops quietly when cancelled", async () => {
    vi.mocked(api.createMt5HistoryRequest).mockResolvedValue(request());
    vi.mocked(api.listMt5HistoryRequests).mockResolvedValue({ items: [request({ status: "running" })] });
    const control = { cancelled: false };
    const run = runHistoryRequest("c1", body, control, () => { control.cancelled = true; });
    await expect(run).rejects.toBeInstanceOf(Cancelled);
  });

  it("words each status", () => {
    expect(progressNote(request())).toBe("Waiting for the bridge.");
    expect(progressNote(request({ status: "failed", error: "boom" }))).toBe("boom");
  });
});
