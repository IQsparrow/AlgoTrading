// @vitest-environment jsdom
import { act, cleanup, render } from "@testing-library/react";
import { StrictMode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Bar } from "../lib/candles";
import type { PaneSpec } from "../lib/indicators";
import { ChartPanel } from "./ChartPanel";

// A chart object that behaves like lightweight-charts: after remove(), every call throws "Object is disposed".
const created: FakeChart[] = [];

class FakeChart {
  disposed = false;
  private ranges = new Set<(range: unknown) => void>();
  guard() {
    if (this.disposed) throw new Error("Object is disposed");
  }
  /** lightweight-charts 4.2: a call on a removed chart does not throw, it schedules a draw that throws when the frame runs. */
  late() {
    if (this.disposed) window.requestAnimationFrame(() => { throw new Error("Object is disposed"); });
  }
  series() {
    return {
      setData: () => this.late(),
      setMarkers: () => this.late(),
      applyOptions: () => this.late(),
      createPriceLine: () => { this.late(); return { applyOptions: () => this.late() }; },
      removePriceLine: () => this.late(),
      priceScale: () => ({ applyOptions: () => this.late() }),
      attachPrimitive: () => this.late(),
      detachPrimitive: () => this.late(),
      priceToCoordinate: () => { this.guard(); return 10; },
      coordinateToPrice: () => { this.guard(); return 10; },
    };
  }
  addCandlestickSeries() { this.guard(); return this.series(); }
  addHistogramSeries() { this.guard(); return this.series(); }
  addLineSeries() { this.guard(); return this.series(); }
  removeSeries() { this.guard(); }
  applyOptions() { this.late(); }
  subscribeCrosshairMove() { this.guard(); }
  clearCrosshairPosition() { this.guard(); }
  setCrosshairPosition() { this.guard(); }
  timeScale() {
    this.guard();
    return {
      subscribeVisibleLogicalRangeChange: (fn: (range: unknown) => void) => { this.guard(); this.ranges.add(fn); },
      unsubscribeVisibleLogicalRangeChange: (fn: (range: unknown) => void) => { this.guard(); this.ranges.delete(fn); },
      getVisibleRange: () => { this.guard(); return null; },
      getVisibleLogicalRange: () => { this.guard(); return { from: 0, to: 10 }; },
      setVisibleLogicalRange: () => this.guard(),
      setVisibleRange: () => this.guard(),
      scrollToRealTime: () => this.guard(),
      fitContent: () => this.guard(),
      width: () => 100,
      height: () => 20,
      logicalToCoordinate: () => 5,
      coordinateToLogical: () => 1,
    };
  }
  remove() {
    this.guard();
    this.disposed = true;
  }
}

vi.mock("lightweight-charts", () => ({
  createChart: () => {
    const chart = new FakeChart();
    created.push(chart);
    return chart;
  },
  CrosshairMode: { Normal: 0 },
  LineStyle: { Solid: 0, Dotted: 1, Dashed: 2 },
}));

const frames: FrameRequestCallback[] = [];
const observers: Array<() => void> = [];

const BARS: Bar[] = [100, 101, 102].map((close, i) => ({ time: (1_700_000_000 + i * 3600) as Bar["time"], open: close - 1, high: close + 1, low: close - 2, close, volume: 5 }));
const PANE: PaneSpec = { id: "rsi", title: "RSI", levels: [30, 70], lines: [{ kind: "line", key: "rsi", title: "RSI", color: "--up", data: [{ time: BARS[0].time as never, value: 40 }] }] };

function panel(panes: PaneSpec[]) {
  return (
    <ChartPanel bars={BARS} timeframe="60m" view={{ key: 1 }} follow overlays={[]} panes={panes} markers={[]} onNearStart={() => undefined}
      onAnchorChange={() => undefined} drawings={[{ id: "h", kind: "hline", price: "100" }]} tool="select" selectedDrawingId={null} replay={false}
      onDrawingsChange={() => undefined} onSelectDrawing={() => undefined} onToolChange={() => undefined} />
  );
}

/** Runs everything a browser would still deliver after React has torn the chart down. */
function flushBrowser() {
  const pending = frames.splice(0);
  for (const fn of pending) fn(0);
  for (const fire of observers) fire();
}

beforeEach(() => {
  created.length = 0;
  frames.length = 0;
  observers.length = 0;
  vi.stubGlobal("requestAnimationFrame", (fn: FrameRequestCallback) => frames.push(fn));
  vi.stubGlobal("cancelAnimationFrame", (id: number) => { frames[id - 1] = () => undefined; });
  vi.stubGlobal("ResizeObserver", class {
    private fn: () => void;
    private live = true;
    constructor(fn: () => void) { this.fn = fn; observers.push(() => this.live && this.fn()); }
    observe() { return; }
    disconnect() { this.live = false; }
  });
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("ChartPanel lifecycle", () => {
  it("does not touch a removed chart when the screen is left (price chart, pane and drawings)", () => {
    const view = render(panel([PANE]));
    act(() => flushBrowser());
    view.unmount();
    expect(() => act(() => flushBrowser())).not.toThrow();
    expect(created.every((chart) => chart.disposed)).toBe(true);
  });

  it("schedules no draw on a chart that was removed while idle (leaving the chart after it settled)", () => {
    const view = render(panel([]));
    act(() => flushBrowser());
    view.unmount();
    expect(() => act(() => flushBrowser())).not.toThrow();
  });

  it("survives a pane being switched off and on and the strict-mode remount that dev builds do", () => {
    const view = render(<StrictMode>{panel([PANE])}</StrictMode>);
    act(() => flushBrowser());
    view.rerender(<StrictMode>{panel([])}</StrictMode>);
    act(() => flushBrowser());
    view.rerender(<StrictMode>{panel([PANE])}</StrictMode>);
    expect(() => act(() => flushBrowser())).not.toThrow();
    view.unmount();
    expect(() => act(() => flushBrowser())).not.toThrow();
  });
});