import { describe, expect, it } from "vitest";
import type { Mt5TlbOverlay } from "../api/mt5";
import type { Bar } from "./candles";
import { chartHash, parseChartHash } from "./mt5Chart";
import { checkTlb, checkTlbRange, DEFAULT_TLB, decodeTlb, encodeTlb, istInputToIso, loadTlb, tlbLines, tlbMarkers, tlbWindow } from "./mt5Tlb";

const bars = [1000, 1060, 1120].map((time) => ({ time, open: 1, high: 2, low: 0, close: 1 }) as Bar);
const params = { swing_length: 5, retest_bars: 20, direction: "both" as const, stop_buffer_ticks: 0, risk_reward: "2", max_bars_in_trade: 0 };
const ev = (epoch: number, marker: Mt5TlbOverlay["markers"][number]["marker"], side: "long" | "short") => ({
  time: "", epoch, kind: "break" as const, side, price: "1", stop: null, target: null, reason: "", marker,
});
const overlay = (over: Partial<Mt5TlbOverlay>): Mt5TlbOverlay => ({
  model: "trendline_breaker", symbol: "X", timeframe: "M1", price: "bid", params, bars: 3, first: null, last: null, hash: "h", segments: [], markers: [], events: [],
  now: { resistance: null, support: null }, ...over,
});

describe("Trendline Breaker overlay helpers", () => {
  it("checks the settings", () => {
    expect(checkTlb(params)).toBeNull();
    expect(checkTlb({ ...params, swing_length: 0 })).toMatch(/Swing length/);
    expect(checkTlb({ ...params, swing_length: 2.5 })).toMatch(/Swing length/);
    expect(checkTlb({ ...params, retest_bars: 5000 })).toMatch(/Retest/);
    expect(checkTlb({ ...params, risk_reward: "-1" })).toMatch(/Risk/);
    expect(checkTlb({ ...params, risk_reward: "abc" })).toMatch(/Risk/);
    expect(checkTlb({ ...params, direction: "up" as never })).toMatch(/Direction/);
  });

  it("round-trips the settings through a chart address and refuses a bad one", () => {
    expect(decodeTlb(encodeTlb({ ...params, swing_length: 3, direction: "short" }))).toEqual({ ...DEFAULT_TLB, swing_length: 3, direction: "short", on: true });
    expect(decodeTlb("0,20,both,0,2,0")).toBeNull();
    expect(decodeTlb(null)).toBeNull();
    const hash = chartHash({ connection: "c", symbol: "XAUUSD.m", timeframe: "M1", tlb: "5,20,both,0,2,0" });
    expect(parseChartHash(hash)?.tlb).toBe("5,20,both,0,2,0");
    expect(parseChartHash(chartHash({ connection: "c", symbol: "S", timeframe: "M1" }))?.tlb).toBeUndefined();
  });

  it("loads saved settings, and the default when they are broken", () => {
    const store = (value: string | null) => ({ getItem: () => value });
    expect(loadTlb(store(null), "k")).toEqual(DEFAULT_TLB);
    expect(loadTlb(store("not json"), "k")).toEqual(DEFAULT_TLB);
    expect(loadTlb(store(JSON.stringify({ ...params, swing_length: 0, on: true })), "k")).toEqual(DEFAULT_TLB);
    expect(loadTlb(store(JSON.stringify({ ...params, swing_length: 7, on: true })), "k").swing_length).toBe(7);
    // Settings saved before the new options: lines and markers on, no From or To.
    expect(loadTlb(store(JSON.stringify({ ...params, on: true })), "k")).toMatchObject({ lines: true, markers: true, from: "", to: "" });
    expect(loadTlb(store(JSON.stringify({ ...params, on: true, lines: false, from: "2026-12-01T09:15" })), "k")).toMatchObject({ lines: false, from: "2026-12-01T09:15" });
    expect(loadTlb(store(JSON.stringify({ ...params, on: true, from: "2026-12-02T09:15", to: "2026-12-01T09:15" })), "k")).toMatchObject({ on: true, from: "", to: "" });
  });

  it("reads From and To as IST times and refuses a range that is backwards", () => {
    expect(istInputToIso("2026-12-01T09:15")).toBe("2026-12-01T03:45:00.000Z");
    expect(istInputToIso("")).toBeNull();
    expect(istInputToIso("tomorrow")).toBeNull();
    expect(checkTlbRange({ from: "", to: "" })).toBeNull();
    expect(checkTlbRange({ from: "2026-12-01T09:15", to: "2026-12-01T15:30" })).toBeNull();
    expect(checkTlbRange({ from: "2026-12-01T15:30", to: "2026-12-01T09:15" })).toMatch(/earlier/);
    expect(checkTlbRange({ from: "nonsense", to: "" })).toMatch(/From/);
  });

  it("asks for every loaded bar, never past the replay cursor, and only from the From time", () => {
    const cursor = "2026-12-10T10:00:00.000Z";
    expect(tlbWindow({ from: "", to: "" }, cursor, 300)).toEqual({ to: cursor, bars: 1500 });
    expect(tlbWindow({ from: "", to: "" }, cursor, 4321)).toEqual({ to: cursor, bars: 4500 });
    expect(tlbWindow({ from: "", to: "" }, cursor, 90000).bars).toBe(20000);
    // To after the cursor cannot reveal later bars; To before it ends the lines there.
    expect(tlbWindow({ from: "", to: "2026-12-20T09:15" }, cursor, 300).to).toBe(cursor);
    expect(tlbWindow({ from: "", to: "2026-12-05T09:15" }, cursor, 300).to).toBe("2026-12-05T03:45:00.000Z");
    expect(tlbWindow({ from: "2026-12-01T09:15", to: "" }, cursor, 300)).toEqual({ to: cursor, from: "2026-12-01T03:45:00.000Z", bars: 1500 });
    // From after the cursor is left out, so the request is never backwards.
    expect(tlbWindow({ from: "2026-12-15T09:15", to: "" }, cursor, 300)).toEqual({ to: cursor, bars: 1500 });
  });

  it("draws a line as two points, dashed when the server says so, and skips lines outside the bars", () => {
    const lines = tlbLines(overlay({
      segments: [
        { side: "long", from_epoch: 900, from_price: "10", to_epoch: 1060, to_price: "11", broken: true, dashed: true, ended: "used" },
        { side: "short", from_epoch: 1000, from_price: "5", to_epoch: 1120, to_price: "6", broken: false, dashed: false, ended: "open" },
        { side: "short", from_epoch: 10, from_price: "5", to_epoch: 20, to_price: "6", broken: false, dashed: false, ended: "dropped" },
      ],
    }), bars);
    expect(lines.map((l) => l.dashed)).toEqual([true, false]);
    expect(lines[0].data).toEqual([{ time: 900, value: 10 }, { time: 1060, value: 11, color: "transparent" }]);
    expect(tlbLines(null, bars)).toEqual([]);
  });

  it("draws every line of a long history in a few series, with the jump between two lines of one series unseen", () => {
    const many = Array.from({ length: 2000 }, (_, i) => ({ time: i * 60, open: 1, high: 2, low: 0, close: 1 }) as Bar);
    const seg = (side: "long" | "short", from: number, to: number, dashed: boolean) => ({
      side, from_epoch: from * 60, from_price: "10", to_epoch: to * 60, to_price: "11", broken: dashed, dashed, ended: dashed ? "used" as const : "open" as const,
    });
    // 400 dashed resistance lines one after another, then two that overlap, and one solid support line.
    const segments = [
      ...Array.from({ length: 400 }, (_, i) => seg("long", i * 4, i * 4 + 2, true)),
      seg("long", 1700, 1800, true), seg("long", 1750, 1900, true), seg("short", 100, 1999, false),
    ];
    const lines = tlbLines(overlay({ segments }), many);
    expect(lines).toHaveLength(3); // dashed resistance, its one overlap, solid support
    const drawn = lines.flatMap((l) => l.data).filter((p) => "value" in p).length;
    expect(drawn).toBe(segments.length * 2); // nothing is dropped, oldest to newest
    const first = lines[0].data;
    // The chart colours a stretch by its starting point: a line's end point is unseen, so the jump to the next line is not drawn.
    expect(first.slice(0, 4)).toEqual([{ time: 0, value: 10 }, { time: 120, value: 11, color: "transparent" }, { time: 240, value: 10 }, { time: 360, value: 11, color: "transparent" }]);
    for (const line of lines) {
      const times = line.data.map((p) => Number(p.time));
      expect(times).toEqual([...times].sort((a, b) => a - b));
      expect(new Set(times).size).toBe(times.length);
    }
    // A line that starts on the bar where another ends cannot share its series (one point per time).
    expect(tlbLines(overlay({ segments: [seg("long", 0, 5, true), seg("long", 5, 9, true)] }), many)).toHaveLength(2);
    expect(tlbLines(overlay({ segments: [seg("long", 0, 5, true), seg("long", 6, 9, true)] }), many)).toHaveLength(1);
  });

  it("shows markers only on bars that are on screen, so a replay never shows a later one", () => {
    const marks = tlbMarkers(overlay({ markers: [ev(1060, "B", "long"), ev(1120, "SL", "short"), ev(5000, "TP", "long"), ev(1000, "CLOSE", "long"), ev(1000, null, "long")] }), bars);
    expect(marks.map((m) => m.text)).toEqual(["CLOSE", "B", "SL"]);
    expect(marks.find((m) => m.text === "SL")).toMatchObject({ position: "aboveBar", color: "--down" });
  });
});
