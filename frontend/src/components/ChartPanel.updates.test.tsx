// @vitest-environment jsdom
import { act, cleanup, render } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Bar } from "../lib/candles";
import type { PaneSpec } from "../lib/indicators";
import { DEFAULT_STYLE, type ChartStyle } from "../lib/chartStyle";
import { ChartPanel, type ChartView } from "./ChartPanel";

/** A lightweight-charts stand-in that records every call, so the tests can count how the chart was fed. */
type Call = { name: string; args: unknown[] };
class FakeSeries {
  calls: Call[] = [];
  constructor(readonly kind: string) {}
  private log(name: string, args: unknown[]) { this.calls.push({ name, args }); }
  count(name: string) { return this.calls.filter((c) => c.name === name).length; }
  setData(...args: unknown[]) { this.log("setData", args); }
  update(...args: unknown[]) { this.log("update", args); }
  setMarkers(...args: unknown[]) { this.log("setMarkers", args); }
  applyOptions(...args: unknown[]) { this.log("applyOptions", args); }
  createPriceLine(...args: unknown[]) { this.log("createPriceLine", args); return { applyOptions: () => undefined }; }
  removePriceLine(...args: unknown[]) { this.log("removePriceLine", args); }
  priceScale() { return { applyOptions: () => undefined }; }
  primitives: unknown[] = [];
  attachPrimitive(p: { attached?: (param: unknown) => void }) { this.primitives.push(p); this.log("attachPrimitive", [p]); }
  detachPrimitive(p: unknown) { this.primitives = this.primitives.filter((x) => x !== p); this.log("detachPrimitive", [p]); }
  priceToCoordinate() { return 10; }
  coordinateToPrice() { return 10; }
}
class FakeChart {
  series: FakeSeries[] = [];
  removed: FakeSeries[] = [];
  options = 0;
  private add(kind: string) { const s = new FakeSeries(kind); this.series.push(s); return s; }
  addCandlestickSeries() { return this.add("candles"); }
  addHistogramSeries() { return this.add("histogram"); }
  addLineSeries() { return this.add("line"); }
  addBarSeries() { return this.add("bar"); }
  addAreaSeries() { return this.add("area"); }
  addBaselineSeries() { return this.add("baseline"); }
  removeSeries(s: FakeSeries) { this.removed.push(s); }
  applyOptions() { this.options += 1; }
  subscribeCrosshairMove() { return; }
  unsubscribeCrosshairMove() { return; }
  clearCrosshairPosition() { return; }
  setCrosshairPosition() { return; }
  timeScale() {
    return {
      subscribeVisibleLogicalRangeChange: () => undefined, unsubscribeVisibleLogicalRangeChange: () => undefined,
      getVisibleRange: () => null, getVisibleLogicalRange: () => ({ from: 0, to: 10 }), setVisibleLogicalRange: () => undefined,
      setVisibleRange: () => undefined, scrollToRealTime: () => undefined, fitContent: () => undefined, applyOptions: () => undefined,
      width: () => 100, height: () => 20, logicalToCoordinate: () => 5, coordinateToLogical: () => 1,
    };
  }
  remove() { return; }
}

const created: FakeChart[] = [];
vi.mock("lightweight-charts", () => ({
  createChart: () => { const chart = new FakeChart(); created.push(chart); return chart; },
  CrosshairMode: { Normal: 0 },
  LineStyle: { Solid: 0, Dotted: 1, Dashed: 2 },
}));

const frames: FrameRequestCallback[] = [];
const T0 = 1_700_000_000;
const bar = (i: number, close = 100 + i): Bar => ({ time: (T0 + i * 3600) as Bar["time"], open: close - 1, high: close + 1, low: close - 2, close, volume: 5 });
const BARS = [0, 1, 2].map((i) => bar(i));
const rsi = (n: number): PaneSpec => ({ id: "rsi", title: "RSI 14", levels: [30, 70], lines: [{ kind: "line", key: "rsi", title: "RSI", color: "--up",
  data: Array.from({ length: n }, (_, i) => ({ time: (T0 + i * 3600) as never, value: 40 + i })) }] });

function panel(over: { bars?: Bar[]; view?: ChartView; timeframe?: "60m" | "15m"; panes?: PaneSpec[]; chartStyle?: ChartStyle } = {}) {
  return (
    <ChartPanel chartStyle={over.chartStyle} bars={over.bars ?? BARS} timeframe={over.timeframe ?? "60m"} view={over.view ?? { key: 1 }} follow overlays={[]} panes={over.panes ?? []}
      markers={[]} onNearStart={() => undefined} onAnchorChange={() => undefined} drawings={[]} tool="select" selectedDrawingId={null} replay={false}
      onDrawingsChange={() => undefined} onSelectDrawing={() => undefined} onToolChange={() => undefined} />
  );
}
const flush = () => { for (const fn of frames.splice(0)) fn(0); };
const chart = () => created[0];
const candles = () => chart().series.find((s) => s.kind === "candles") as FakeSeries;
const lastUpdate = () => { const updates = candles().calls.filter((c) => c.name === "update"); return updates[updates.length - 1]?.args[0]; };

beforeEach(() => {
  created.length = 0;
  frames.length = 0;
  vi.stubGlobal("requestAnimationFrame", (fn: FrameRequestCallback) => frames.push(fn));
  vi.stubGlobal("cancelAnimationFrame", (id: number) => { frames[id - 1] = () => undefined; });
  vi.stubGlobal("ResizeObserver", class { observe() { return; } disconnect() { return; } });
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  document.documentElement.removeAttribute("data-theme");
});

describe("ChartPanel chart types (C-2)", () => {
  const style = (type: ChartStyle["type"]): ChartStyle => ({ ...DEFAULT_STYLE, type });
  const live = (kind: string) => { const found = chart().series.filter((s) => s.kind === kind && !chart().removed.includes(s)); return found[found.length - 1]; };
  const lastSet = (s: FakeSeries) => { const sets = s.calls.filter((c) => c.name === "setData"); return sets[sets.length - 1]?.args[0] as Array<Record<string, number>>; };

  it("draws a line over see-through candles and keeps it live", () => {
    const view = render(panel({ chartStyle: style("line") }));
    const line = live("line");
    expect(lastSet(line).map((p) => p.value)).toEqual([100, 101, 102]);
    const candleLook = candles().calls.filter((c) => c.name === "applyOptions").map((c) => c.args[0] as Record<string, unknown>);
    expect(candleLook.some((o) => o.upColor === "transparent" && o.downColor === "transparent")).toBe(true);
    view.rerender(panel({ chartStyle: style("line"), bars: [...BARS.slice(0, 2), bar(2, 109)] }));
    const updates = line.calls.filter((c) => c.name === "update");
    expect((updates[updates.length - 1].args[0] as { value: number }).value).toBe(109);
  });

  it("swaps the drawn series when the type changes, without a new chart", () => {
    const view = render(panel({ chartStyle: style("area") }));
    const area = live("area");
    view.rerender(panel({ chartStyle: style("bars") }));
    expect(chart().removed).toContain(area);
    const bars = live("bar");
    expect(lastSet(bars)[2]).toMatchObject({ open: 101, high: 103, low: 100, close: 102 });
    view.rerender(panel({ chartStyle: style("candles") }));
    expect(chart().removed).toContain(bars);
    expect(created).toHaveLength(1);
  });

  it("feeds Heikin Ashi values to the candles while the volume stays on real bars", () => {
    render(panel({ chartStyle: style("heikin") }));
    const [first] = lastSet(candles());
    expect(first).toMatchObject({ open: 99.5, close: 99.5 }); // (99 + 100) / 2 and (99 + 101 + 98 + 100) / 4
    const volume = chart().series.find((s) => s.kind === "histogram") as FakeSeries;
    expect(lastSet(volume)).toHaveLength(3);
  });
});

describe("ChartPanel volume profile (C-3)", () => {
  it("attaches the profile to the price series, gives it the real bars, and takes it off again without a new chart", () => {
    const on: ChartStyle = { ...DEFAULT_STYLE, volumeProfile: true };
    const view = render(panel());
    expect(candles().count("attachPrimitive")).toBe(0);
    view.rerender(panel({ chartStyle: on }));
    expect(candles().primitives).toHaveLength(1);
    const primitive = candles().primitives[0] as { attached: (p: unknown) => void; visibleProfile: () => { total: number; rows: unknown[] } | null };
    primitive.attached({ chart: chart(), series: candles(), requestUpdate: () => undefined });
    const profile = primitive.visibleProfile();
    expect(profile?.total).toBe(15); // three bars of volume 5, all on screen (logical 0 to 10)
    expect(profile?.rows).toHaveLength(24);
    view.rerender(panel({ chartStyle: DEFAULT_STYLE }));
    expect(candles().primitives).toHaveLength(0);
    expect(created).toHaveLength(1);
  });
});

describe("ChartPanel feeds the chart in small steps", () => {
  it("sends a live change of the last bar with update(), not a full setData", () => {
    const view = render(panel());
    const before = candles().count("setData");
    view.rerender(panel({ bars: [...BARS.slice(0, 2), bar(2, 105)] }));
    expect(candles().count("setData")).toBe(before);
    expect(candles().count("update")).toBe(1);
    expect((lastUpdate() as { close: number }).close).toBe(105);
  });

  it("appends a newly closed bar with update() too", () => {
    const view = render(panel());
    const before = candles().count("setData");
    view.rerender(panel({ bars: [...BARS, bar(3)] }));
    expect(candles().count("setData")).toBe(before);
    expect(candles().count("update")).toBeGreaterThanOrEqual(1);
    expect((lastUpdate() as { time: number }).time).toBe(T0 + 3 * 3600);
  });

  it("re-sends the whole series only when older bars arrive in front", () => {
    const view = render(panel());
    const before = candles().count("setData");
    view.rerender(panel({ bars: [bar(-1), ...BARS] }));
    expect(candles().count("setData")).toBe(before + 1);
  });

  it("keeps the same chart when the instrument or timeframe changes", () => {
    const view = render(panel());
    view.rerender(panel({ bars: [bar(10), bar(11)], timeframe: "15m", view: { key: 2 } }));
    view.rerender(panel({ bars: [bar(20)], timeframe: "60m", view: { key: 3 } }));
    expect(created).toHaveLength(1);
  });

  it("keeps an oscillator pane's series when a new indicator value arrives", () => {
    const view = render(panel({ panes: [rsi(3)] }));
    const panes = created.length;
    const lines = created.flatMap((c) => c.series.filter((s) => s.kind === "line")).length;
    view.rerender(panel({ bars: [...BARS, bar(3)], panes: [rsi(4)] }));
    expect(created).toHaveLength(panes);
    expect(created.flatMap((c) => c.removed)).toEqual([]);
    expect(created.flatMap((c) => c.series.filter((s) => s.kind === "line"))).toHaveLength(lines);
  });

  it("does not re-send an oscillator line whose values did not change", () => {
    const view = render(panel({ panes: [rsi(3)] }));
    const line = created[1].series.find((s) => s.kind === "line") as FakeSeries;
    const before = line.count("setData");
    view.rerender(panel({ panes: [rsi(3)] })); // a new array with the same values
    expect(line.count("setData")).toBe(before);
  });
});

describe("ChartPanel follows the theme", () => {
  it("re-colours the open chart when the theme changes, without making a new one", async () => {
    render(panel());
    const before = chart().options;
    const candleColours = candles().count("applyOptions");
    await act(async () => { document.documentElement.setAttribute("data-theme", "light"); await Promise.resolve(); });
    expect(created).toHaveLength(1);
    expect(chart().options).toBeGreaterThan(before);
    expect(candles().count("applyOptions")).toBeGreaterThan(candleColours);
  });
});

describe("Drawing layer", () => {
  it("schedules no animation frame while nothing changes", async () => {
    render(panel());
    act(() => flush());
    expect(frames).toHaveLength(0);
    await act(async () => { await new Promise((r) => setTimeout(r, 30)); });
    expect(frames).toHaveLength(0);
  });
});
