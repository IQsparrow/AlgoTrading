import { createChart, CrosshairMode, type IChartApi, type ISeriesApi, type Time, type UTCTimestamp } from "lightweight-charts";
import { formatAxisTime, formatIst } from "../../lib/candles";
import { removeChart } from "../../lib/chartLifecycle";
import { movedRange } from "../../lib/flowProfile";

/** What the charts of counted bars have in common. A quiet bar has no prices. */
export interface FlowBar { time: string; open: string | null; high: string | null; low: string | null; close: string | null; complete: boolean }
export interface Drawn { bars: readonly FlowBar[]; stepMs: number }
export const NOTHING_DRAWN: Drawn = { bars: [], stepMs: 0 };

const FIRST_BARS = 120;
/** Bars of free space at the right. */
const ROOM = 14;

export const ink = (token: string) => getComputedStyle(document.documentElement).getPropertyValue(token).trim();
export const barTime = (bar: { time: string }) => (Date.parse(bar.time) / 1000) as UTCTimestamp;
export const epoch = (time: Time) => Number(time);

/** An empty chart in Indian time that keeps the same bars on screen when its box changes size. */
export function openFlowChart(el: HTMLElement): { chart: IChartApi; close: () => void } {
  const chart = createChart(el, {
    width: el.clientWidth, height: el.clientHeight,
    layout: { fontSize: 12, fontFamily: "JetBrains Mono" },
    crosshair: { mode: CrosshairMode.Normal },
    rightPriceScale: { minimumWidth: 72 },
    timeScale: { timeVisible: true, secondsVisible: false, tickMarkFormatter: (time: Time, kind: number) => formatAxisTime(epoch(time), kind >= 3) },
    localization: { timeFormatter: (time: Time) => formatIst(epoch(time), true) },
  });
  const size = new ResizeObserver(() => {
    const view = chart.timeScale().getVisibleLogicalRange();
    chart.applyOptions({ width: el.clientWidth, height: el.clientHeight });
    if (view !== null) chart.timeScale().setVisibleLogicalRange(view); // the same bars, not the same width of a bar
  });
  size.observe(el);
  return { chart, close: () => { size.disconnect(); removeChart(chart); } };
}

export function paintFlowChart(chart: IChartApi, candles: ISeriesApi<"Candlestick">) {
  const [muted, line, strong, up, down] = ["--muted", "--line", "--line-strong", "--up", "--down"].map(ink);
  chart.applyOptions({
    layout: { background: { color: ink("--chart") }, textColor: muted }, grid: { vertLines: { color: line }, horzLines: { color: line } },
    rightPriceScale: { borderColor: strong }, timeScale: { borderColor: strong },
  });
  candles.applyOptions({ upColor: up, downColor: down, wickUpColor: up, wickDownColor: down });
}

/** Candles, muted where trades are missing. */
export function candleData(bars: readonly FlowBar[]) {
  const muted = ink("--muted");
  return bars.map((bar) => (bar.close === null ? { time: barTime(bar) } : {
    time: barTime(bar), open: Number(bar.open), high: Number(bar.high), low: Number(bar.low), close: Number(bar.close),
    ...(bar.complete ? {} : { color: muted, wickColor: muted }),
  }));
}

/** Call with the view from before the new data was set. */
export function keepView(chart: IChartApi, view: { from: number; to: number } | null, before: Drawn, now: Drawn) {
  if (now.bars.length === 0) return;
  const first = firstView(now.bars.length);
  const moved = view !== null && before.stepMs === now.stepMs && before.bars.length > 0 && !untouched(view, before.bars.length);
  chart.timeScale().setVisibleLogicalRange(moved ? movedRange(view, before.bars, now.bars, now.stepMs) : first);
}

/** The newest bars. Few bars are drawn wide, so this view grows with them until somebody moves or zooms the chart. */
export const firstView = (count: number) => ({ from: Math.max(-2, count - FIRST_BARS), to: count - 1 + ROOM });

const untouched = (view: { from: number; to: number }, count: number) => {
  const first = firstView(count);
  return Math.abs(view.from - first.from) < 0.5 && Math.abs(view.to - first.to) < 0.5;
};
