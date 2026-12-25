// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as client from "./client";
import { decodeCells, openDom, openFootprint, openHeatmap, type HeatMessage, type LinkState } from "./orderflowSocket";

vi.mock("./client", () => ({ freshToken: vi.fn(), renewSession: vi.fn() }));

class FakeSocket {
  static all: FakeSocket[] = [];
  sent: Record<string, unknown>[] = [];
  closed = false;
  onopen: (() => void) | null = null;
  onmessage: ((event: { data: string }) => void) | null = null;
  onclose: ((event: { code: number }) => void) | null = null;
  constructor(readonly url: string) { FakeSocket.all.push(this); }
  send(text: string) { this.sent.push(JSON.parse(text) as Record<string, unknown>); }
  close() { this.closed = true; }
  tell(message: object) { this.onmessage?.({ data: JSON.stringify(message) }); }
}
const latest = () => FakeSocket.all[FakeSocket.all.length - 1];
const wait = (ms: number) => vi.advanceTimersByTimeAsync(ms);
const heat = (seq: number, data: object = {}, type = "update") => ({ channel: "heatmap", type, seq, status: "VALID", reason: "", best: [100, 101], data });

let messages: HeatMessage[];
let links: LinkState[];
let close: () => void;

beforeEach(async () => {
  vi.useFakeTimers();
  vi.stubGlobal("WebSocket", FakeSocket);
  vi.mocked(client.freshToken).mockReset().mockResolvedValue("a-token");
  vi.mocked(client.renewSession).mockReset().mockResolvedValue(true);
  FakeSocket.all = [];
  messages = [];
  links = [];
  close = openHeatmap("mock:GOLD", { row: 5, minutes: 15 }, (m) => messages.push(m), (l) => links.push(l));
  await wait(0);
});
afterEach(() => { close(); vi.useRealTimers(); vi.unstubAllGlobals(); });

describe("the live heatmap connection", () => {
  it("signs in with the first message and never in the address", () => {
    expect(latest().url).toBe("ws://localhost:3000/api/v1/orderflow/ws");
    latest().onopen?.();
    expect(latest().sent).toEqual([
      { type: "auth", token: "a-token" },
      { type: "subscribe", channel: "heatmap", instrument_id: "mock:GOLD", params: { row: 5, minutes: 15 } },
    ]);
  });

  it("hands over columns and trades", () => {
    const cells = btoa(String.fromCharCode(1, 0, 0, 0, 0, 1, 0, 0, 255, 255, 255, 255));
    expect([...decodeCells(cells)]).toEqual([1, 256, 4_294_967_295]);
    latest().tell(heat(1, { first: true, last: false, columns: [{ t: 1000, first: 20, bid: 100, ask: 101, cells }], trades: [[1, 1500, 100, 7, -1]] }, "snapshot"));
    expect(messages[0]).toMatchObject({ type: "snapshot", first: true, last: false, best: [100, 101], trades: [[1, 1500, 100, 7, -1]] });
    expect([...messages[0].columns[0].cells]).toEqual([1, 256, 4_294_967_295]);
    latest().tell(heat(2));
    expect(messages[1]).toMatchObject({ first: false, last: true, columns: [] });
    expect(links[links.length - 1]).toEqual({ connected: true, text: "" });
  });

  it("loads again when a message is lost", async () => {
    latest().tell(heat(1));
    latest().tell(heat(3));
    expect(messages).toHaveLength(1);
    expect(FakeSocket.all[0].closed).toBe(true);
    await wait(0);
    expect(FakeSocket.all).toHaveLength(2);
    latest().tell(heat(1, { first: true }, "snapshot"));
    expect(messages[1].first).toBe(true);
  });

  it("connects again after a loss, waiting longer each time", async () => {
    latest().onclose?.({ code: 1006 });
    expect(links[links.length - 1].text).toContain("connection was lost");
    await wait(999);
    expect(FakeSocket.all).toHaveLength(1);
    await wait(1);
    expect(FakeSocket.all).toHaveLength(2);
    latest().onclose?.({ code: 1006 });
    await wait(1999);
    expect(FakeSocket.all).toHaveLength(2);
    await wait(1);
    expect(FakeSocket.all).toHaveLength(3);
  });

  it("notices a silent line; a sign of life keeps it", async () => {
    await wait(9000);
    latest().tell({ channel: "alive" });
    await wait(9000);
    expect(FakeSocket.all[0].closed).toBe(false);
    await wait(1000);
    expect(FakeSocket.all[0].closed).toBe(true);
    expect(links[links.length - 1].text).toContain("silent");
  });

  it("renews the sign-in when it ended, and says when too many screens are open", async () => {
    latest().onclose?.({ code: 4401 });
    await wait(1000);
    expect(client.renewSession).toHaveBeenCalledOnce();
    expect(FakeSocket.all).toHaveLength(2);
    latest().onclose?.({ code: 4429 });
    expect(links[links.length - 1].text).toContain("Four of these screens");
    await wait(9_999);
    expect(FakeSocket.all).toHaveLength(2);
  });

  it("says when a screen is for the owner only, and does not keep knocking", async () => {
    latest().onclose?.({ code: 4403 });
    expect(links[links.length - 1].text).toBe("This screen is for the server owner only.");
    await wait(59_999);
    expect(FakeSocket.all).toHaveLength(1);
  });

  it("opens the footprint and the ladder the same way", async () => {
    const got: unknown[] = [];
    const ends = [openFootprint("mock:GOLD", { interval: "1m", row: 10, bars: 60, ratio: 3, min_qty: "1" }, (m) => got.push(m), () => {})];
    await wait(0);
    latest().onopen?.();
    expect(latest().sent[1]).toMatchObject({ channel: "footprint", params: { interval: "1m", min_qty: "1" } });
    latest().tell({ ...heat(1, { bars: [{ t: 1 }], first: true, last: false }, "snapshot"), channel: "footprint" });
    ends.push(openDom("mock:GOLD", { row: 1, half: 15, minutes: 15 }, (m) => got.push(m), () => {}));
    await wait(0);
    latest().tell({ ...heat(1, { rows: null, imbalance: [] }), channel: "dom" });
    latest().tell({ ...heat(2), channel: "dom" });
    expect(got).toMatchObject([{ first: true, last: false, bars: [{ t: 1 }] }, { ladder: { rows: null } }, { ladder: null, best: [100, 101] }]);
    for (const end of ends) end();
  });

  it("stays closed once closed", async () => {
    close();
    expect(latest().closed).toBe(true);
    await wait(60_000);
    expect(FakeSocket.all).toHaveLength(1);
  });
});
