import { describe, expect, it } from "vitest";
import type { Bar } from "./candles";
import { buildSignalMarkers, TIMING_NOTE, isOutsideSignal, isIndexDeployment, waitingLine, INDEX_HINT, signalAtIso, signalConfirm, statusBadge, webhookBodyText, webhookUrl } from "./signals";

const secs = (iso: string) => Math.floor(Date.parse(iso) / 1000);

function bar(iso: string): Bar {
  return { time: secs(iso), open: 1, high: 1, low: 1, close: 1, volume: 0 } as Bar;
}

describe("buildSignalMarkers", () => {
  const bars = [bar("2024-01-01T03:45:00Z"), bar("2024-01-01T04:00:00Z"), bar("2024-01-01T04:15:00Z")];

  it("maps entries and exits to markers on loaded bars, sorted by time", () => {
    const markers = buildSignalMarkers(
      [
        { ts: "2024-01-01T04:00:00+00:00", type: "EXIT", reason: "exit" },
        { ts: "2024-01-01T03:45:00+00:00", type: "ENTER_LONG", reason: "entry" },
      ],
      bars,
    );
    expect(markers.map((m) => m.text)).toEqual(["ENTER", "EXIT"]);
    expect(markers[0]).toMatchObject({ time: secs("2024-01-01T03:45:00Z"), position: "belowBar", shape: "arrowUp" });
    expect(markers[1]).toMatchObject({ time: secs("2024-01-01T04:00:00Z"), position: "aboveBar", shape: "arrowDown" });
  });

  it("drops signals on bars that are not loaded (beyond the replay cursor)", () => {
    const markers = buildSignalMarkers(
      [{ ts: "2024-01-01T09:00:00+00:00", type: "ENTER_LONG", reason: "later" }],
      bars,
    );
    expect(markers).toEqual([]);
  });

  it("returns no markers for an empty signal list", () => {
    expect(buildSignalMarkers([], bars)).toEqual([]);
  });

  it("maps short entry and cover without treating them as a long exit", () => {
    const markers = buildSignalMarkers(
      [
        { ts: "2024-01-01T03:45:00+00:00", type: "ENTER_SHORT", reason: "short" },
        { ts: "2024-01-01T04:00:00+00:00", type: "EXIT_SHORT", reason: "cover" },
      ],
      bars,
    );
    expect(markers.map((m) => m.text)).toEqual(["SHORT", "COVER"]);
    expect(markers[0]).toMatchObject({ position: "aboveBar", shape: "arrowDown" });
    expect(markers[1]).toMatchObject({ position: "belowBar", shape: "arrowUp" });
  });
});

describe("outside signals", () => {
  it("states the timing and the paper-only consequence in the confirm", () => {
    const c = signalConfirm("ENTER_SHORT", "NIFTY 50");
    expect(c.title).toBe("Enter short on NIFTY 50?");
    expect(c.consequence).toContain("ENTER_SHORT");
    expect(c.consequence).toContain(TIMING_NOTE);
    expect(c.consequence).toContain("no real order is placed");
    expect(TIMING_NOTE).toBe("A signal is decided when the current bar closes and fills at the next bar's open.");
  });
  it("recognises outside-signal deployments only", () => {
    expect(isOutsideSignal({ signal_source: "external" })).toBe(true);
    expect(isOutsideSignal({ signal_source: "rules" })).toBe(false);
    expect(isOutsideSignal({})).toBe(false);
  });
  it("picks a badge per status", () => {
    expect(statusBadge("CONSUMED")).toBe("reviewed");
    expect(statusBadge("PENDING")).toBe("live-paper");
    expect(statusBadge("IGNORED")).toBe("status");
    expect(statusBadge("EXPIRED")).toBe("status");
  });
  it("builds the webhook URL without a double slash and formats the body", () => {
    expect(webhookUrl("http://x.test/", "/api/v1/signals/webhook")).toBe("http://x.test/api/v1/signals/webhook");
    expect(webhookBodyText({ token: "t", webhook_path: "/p", body_example: { token: "t", action: "ENTER_LONG" } })).toBe('{\n  "token": "t",\n  "action": "ENTER_LONG"\n}');
  });
});

describe("signalAtIso", () => {
  it("turns an IST wall-clock input into an aware timestamp and refuses the rest", () => {
    expect(signalAtIso("2026-11-25T10:05")).toBe("2026-11-25T10:05:00+05:30");
    for (const bad of ["", "2026-11-25", "2026-11-25T24:00", "2026-11-25T10:60", "25/11/2026 10:05"]) expect(signalAtIso(bad)).toBeNull();
  });
});

describe("waiting and index hints", () => {
  it("shows the waiting note only for a waiting signal that has one", () => {
    expect(waitingLine({ waiting_for_bars: true, waiting_note: " Needs a newer bar. " })).toBe("Needs a newer bar.");
    expect(waitingLine({ waiting_for_bars: false, waiting_note: "x" })).toBeNull();
    expect(waitingLine({ waiting_for_bars: true, waiting_note: "" })).toBeNull();
    expect(waitingLine({})).toBeNull();
  });
  it("recognises an index deployment", () => {
    const inst = (segment: string) => ({ instrument: { symbol: "S", segment, expiry: null, strike: null, option_type: null } });
    expect(isIndexDeployment(inst("IDX"))).toBe(true);
    expect(isIndexDeployment(inst("EQ"))).toBe(false);
    expect(isIndexDeployment({ instrument: null })).toBe(false);
    expect(INDEX_HINT).toContain("size below one lot or insufficient cash");
  });
});
