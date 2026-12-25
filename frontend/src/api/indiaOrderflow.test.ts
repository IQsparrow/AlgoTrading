import { beforeEach, describe, expect, it, vi } from "vitest";
import { apiRequest } from "./client";
import { getIndiaFeed, getIndiaProviders, getIndiaWatchList, openIndiaDom, openIndiaHeatmap, saveIndiaWatchList, startIndiaFeed, stopIndiaFeed } from "./indiaOrderflow";
import { openChannel } from "./orderflowSocket";

vi.mock("./client", () => ({ apiRequest: vi.fn() }));
vi.mock("./orderflowSocket", () => ({ openChannel: vi.fn(), decodeCells: (text: string) => Uint32Array.from([text.length]) }));

beforeEach(() => { vi.mocked(apiRequest).mockReset().mockResolvedValue({ providers: [] }); });

describe("Indian order-flow client", () => {
  it("opens the ladder on its own address, never the gold one", () => {
    openIndiaDom("NSE_FO:NIFTY:2026-12-29:FUT", { row: 1, half: 15 }, vi.fn(), vi.fn());
    expect(vi.mocked(openChannel).mock.calls[0].slice(0, 5)).toEqual(["/api/v1/india-orderflow/ws", "dom", "NSE_FO:NIFTY:2026-12-29:FUT", { row: 1, half: 15 }, undefined]);
  });

  it("calls the server's own addresses and sends the source as JSON", async () => {
    await getIndiaProviders();
    await getIndiaFeed();
    await startIndiaFeed("simulated");
    await stopIndiaFeed();
    expect(vi.mocked(apiRequest).mock.calls).toEqual([
      ["/api/v1/india-orderflow/providers", { signal: undefined }],
      ["/api/v1/india-orderflow/feed-health", { signal: undefined }],
      ["/api/v1/india-orderflow/feed/start", { method: "POST", body: '{"source":"simulated"}' }],
      ["/api/v1/india-orderflow/feed/stop", { method: "POST" }],
    ]);
  });

  it("reads and saves the watch list, without the exchange", async () => {
    await getIndiaWatchList();
    await saveIndiaWatchList([{ underlying: "SENSEX", exchange: "BSE", future: true, next_future: false, strikes_around: null, option_expiries: 1 }]);
    expect(vi.mocked(apiRequest).mock.calls).toEqual([
      ["/api/v1/india-orderflow/watch-list", { signal: undefined }],
      ["/api/v1/india-orderflow/watch-list", { method: "PUT", body: '{"items":[{"underlying":"SENSEX","future":true,"next_future":false,"strikes_around":null,"option_expiries":1}]}' }],
    ]);
  });

  it("turns heatmap messages into columns, and a missing side into no price", () => {
    const got = vi.fn();
    vi.mocked(openChannel).mockReset();
    openIndiaHeatmap("X", { row: 1, minutes: 15 }, got, vi.fn());
    const [path, channel, , params, , onMessage] = vi.mocked(openChannel).mock.calls[0];
    expect([path, channel, params]).toEqual(["/api/v1/india-orderflow/ws", "heatmap", { row: 1, minutes: 15 }]);
    const send = (best: unknown, data: object) => onMessage({ status: "STALE", reason: "", best, data } as never);
    send([1, 2], { first: true, last: false, columns: [{ t: 0, first: 1, bid: 1, ask: 2, cells: "abcd", last: 1, stale: true }] });
    send([null, 2], {});
    expect(got.mock.calls.map((c) => c[0])).toEqual([
      { status: "STALE", reason: "", best: [1, 2], first: true, last: false, trades: [], columns: [{ t: 0, first: 1, bid: 1, ask: 2, cells: Uint32Array.from([4]), last: 1, stale: true }] },
      { status: "STALE", reason: "", best: null, first: false, last: true, trades: [], columns: [] },
    ]);
  });
});
