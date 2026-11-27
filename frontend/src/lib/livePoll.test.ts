import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { LivePollHub, pollKey } from "./livePoll";

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());

function setup() {
  const fetcher = vi.fn(async (id: string, tf: string) => ({ id, tf, n: fetcher.mock.calls.length }));
  const hub = new LivePollHub(fetcher, 3000);
  const listener = () => ({ onData: vi.fn(), onError: vi.fn() });
  return { fetcher, hub, listener };
}

describe("LivePollHub", () => {
  it("polls once for two panes on the same instrument and timeframe, and tells both", async () => {
    const { fetcher, hub, listener } = setup();
    const a = listener();
    const b = listener();
    hub.subscribe("nifty", "5m", a);
    await vi.advanceTimersByTimeAsync(0);
    hub.subscribe("nifty", "5m", b);
    expect(fetcher).toHaveBeenCalledTimes(1);
    expect(b.onData).toHaveBeenCalledOnce(); // gets the newest answer at once, without a request
    await vi.advanceTimersByTimeAsync(3000);
    expect(fetcher).toHaveBeenCalledTimes(2);
    expect(a.onData).toHaveBeenCalledTimes(2);
    expect(b.onData).toHaveBeenCalledTimes(2);
  });

  it("polls separately for a different timeframe or instrument", async () => {
    const { fetcher, hub, listener } = setup();
    hub.subscribe("nifty", "5m", listener());
    hub.subscribe("nifty", "15m", listener());
    hub.subscribe("bank", "5m", listener());
    hub.subscribe("bank", "5m", listener());
    await vi.advanceTimersByTimeAsync(0);
    expect(hub.activeKeys().sort()).toEqual([pollKey("bank", "5m"), pollKey("nifty", "15m"), pollKey("nifty", "5m")]);
    expect(fetcher).toHaveBeenCalledTimes(3);
    await vi.advanceTimersByTimeAsync(3000);
    expect(fetcher).toHaveBeenCalledTimes(6);
  });

  it("keeps polling while any pane still listens and stops when the last one leaves", async () => {
    const { fetcher, hub, listener } = setup();
    const off1 = hub.subscribe("nifty", "5m", listener());
    const off2 = hub.subscribe("nifty", "5m", listener());
    await vi.advanceTimersByTimeAsync(0);
    off1();
    expect(hub.listenerCount("nifty", "5m")).toBe(1);
    await vi.advanceTimersByTimeAsync(3000);
    expect(fetcher).toHaveBeenCalledTimes(2);
    off2();
    expect(hub.activeKeys()).toEqual([]);
    await vi.advanceTimersByTimeAsync(9000);
    expect(fetcher).toHaveBeenCalledTimes(2);
  });

  it("stops the poll for a pane that is paused (unsubscribed) while others keep theirs", async () => {
    const { fetcher, hub, listener } = setup();
    const paused = hub.subscribe("bank", "1d", listener());
    hub.subscribe("nifty", "5m", listener());
    await vi.advanceTimersByTimeAsync(0);
    paused();
    await vi.advanceTimersByTimeAsync(3000);
    expect(fetcher.mock.calls.map(([id]) => id)).toEqual(["bank", "nifty", "nifty"]);
  });

  it("does not start a second request while one is still in flight", async () => {
    let release: () => void = () => undefined;
    const fetcher = vi.fn(() => new Promise<string>((resolve) => { release = () => resolve("x"); }));
    const hub = new LivePollHub(fetcher, 1000);
    const l = { onData: vi.fn(), onError: vi.fn() };
    hub.subscribe("a", "1m", l);
    await vi.advanceTimersByTimeAsync(3500);
    expect(fetcher).toHaveBeenCalledTimes(1);
    release();
    await vi.advanceTimersByTimeAsync(0);
    expect(l.onData).toHaveBeenCalledWith("x");
  });

  it("reports an error to every pane on the series and carries on", async () => {
    const fetcher = vi.fn().mockRejectedValueOnce(new Error("down")).mockResolvedValue("ok");
    const hub = new LivePollHub(fetcher, 1000);
    const a = { onData: vi.fn(), onError: vi.fn() };
    const b = { onData: vi.fn(), onError: vi.fn() };
    hub.subscribe("a", "1m", a);
    hub.subscribe("a", "1m", b);
    await vi.advanceTimersByTimeAsync(0);
    expect(a.onError).toHaveBeenCalledOnce();
    expect(b.onError).toHaveBeenCalledOnce();
    await vi.advanceTimersByTimeAsync(1000);
    expect(a.onData).toHaveBeenCalledWith("ok");
  });

  it("drops a late answer for a series nobody listens to any more", async () => {
    let release: (v: string) => void = () => undefined;
    const fetcher = vi.fn(() => new Promise<string>((resolve) => { release = resolve; }));
    const hub = new LivePollHub(fetcher, 1000);
    const l = { onData: vi.fn(), onError: vi.fn() };
    const off = hub.subscribe("a", "1m", l);
    off();
    release("late");
    await vi.advanceTimersByTimeAsync(0);
    expect(l.onData).not.toHaveBeenCalled();
  });
});
