import { useEffect, useRef, useState } from "react";
import {
  createChart,
  CrosshairMode,
  LineStyle,
  type IChartApi,
  type IPriceLine,
  type ISeriesApi,
  type LogicalRange,
  type SeriesType,
  type Time,
  type UTCTimestamp,
} from "lightweight-charts";
import type { Mt5Timeframe } from "../api/mt5";
import type { Timeframe } from "../api/types";
import { type Bar, formatAxisTime, formatIst, isIntraday } from "../lib/candles";
import { removeChart } from "../lib/chartLifecycle";
import { formatChange, formatPrice, formatVolume, legendAt } from "../lib/market";
import { istUtcText } from "../lib/mt5Market";
import type { OverlayLine, PaneSpec } from "../lib/indicators";
import type { SignalMarker } from "../lib/signals";
import type { Drawing, DrawingTool } from "../lib/drawingsStore";
import { DrawingLayer } from "./DrawingLayer";

/**
 * Viewport request. A new `key` resets the view. `time` is the reference bar and
 * `align` decides whether it sits at the left edge ("start") or the right edge ("end").
 */
export interface ChartView {
  key: number;
  time?: number;
  align?: "start" | "end";
}

const VISIBLE_BARS = 150;
const RIGHT_PAD_BARS = 5;
/** Ask for earlier history when the left edge is within this many bars. */
const NEAR_START_BARS = 30;

function paint(color: string): string {
  // Indicator colours are tokens; anything else falls back to the neutral text colour.
  return getComputedStyle(document.documentElement).getPropertyValue(color.startsWith("--") ? color : "--text").trim();
}
/** Same price-axis width on both charts so their bars line up. */
const PRICE_SCALE_WIDTH = 72;

/** A horizontal line on the price pane (for example the broker's bid and ask). Numbers are for drawing only. */
export interface PriceLineSpec {
  key: string;
  price: number;
  title: string;
  color: string;
}

interface Props {
  bars: Bar[];
  timeframe: Timeframe | Mt5Timeframe;
  view: ChartView;
  /** True while showing the live edge; the chart then keeps the newest bar in view. */
  follow: boolean;
  /** Lines drawn on the price pane, aligned to `bars`. */
  overlays: OverlayLine[];
  /** Oscillator panes below the price chart, one chart each, top to bottom. */
  panes: PaneSpec[];
  /** Digits after the decimal point for prices (broker symbols); the Indian charts leave it unset. */
  digits?: number;
  /** Also show UTC beside IST in the hover legend. */
  showUtc?: boolean;
  /** Extra lines on the price pane, such as bid and ask. Leave empty while replaying. */
  priceLines?: PriceLineSpec[];
  /** A candle built from live quotes that has not closed: drawn hollow, apart from the closed bars. */
  forming?: Bar | null;
  /** Strategy signal markers on the candle series. */
  markers: SignalMarker[];
  onNearStart: () => void;
  onAnchorChange: (time: number) => void;
  /** Drawings for this instrument and timeframe, and how they are edited. */
  drawings: Drawing[];
  tool: DrawingTool;
  selectedDrawingId: string | null;
  /** True while replaying: drawings are cut off at the newest bar. */
  replay: boolean;
  onDrawingsChange: (next: Drawing[]) => void;
  onSelectDrawing: (id: string | null) => void;
  onToolChange: (tool: DrawingTool) => void;
  /** Crosshair time from another pane (sync mode), or null. */
  syncTime?: number | null;
  /** Reports this pane's own crosshair time while the pointer is over it. */
  onCrosshairTime?: (time: number | null) => void;
}

function asEpoch(time: Time): number {
  return typeof time === "number" ? time : Number.NaN;
}

function applyView(chart: IChartApi, bars: Bar[], view: ChartView): void {
  if (bars.length === 0) {
    return;
  }
  const last = bars.length - 1;
  let index = last;
  if (view.time !== undefined) {
    const target = view.time;
    const found = bars.findIndex((b) => b.time >= target);
    index = found === -1 ? last : found;
  }

  const scale = chart.timeScale();
  if (view.align === "start") {
    scale.setVisibleLogicalRange({ from: index, to: index + VISIBLE_BARS });
  } else {
    scale.setVisibleLogicalRange({
      from: index - VISIBLE_BARS + 1,
      to: index + RIGHT_PAD_BARS,
    });
  }
}

export function ChartPanel({
  bars,
  timeframe,
  view,
  follow,
  overlays,
  panes,
  digits,
  showUtc = false,
  priceLines = [],
  forming = null,
  markers,
  onNearStart,
  onAnchorChange,
  drawings,
  tool,
  selectedDrawingId,
  replay,
  onDrawingsChange,
  onSelectDrawing,
  onToolChange,
  syncTime = null,
  onCrosshairTime,
}: Props) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const candlesRef = useRef<ISeriesApi<"Candlestick"> | null>(null);
  const volumeRef = useRef<ISeriesApi<"Histogram"> | null>(null);
  const priceLineRef = useRef<IPriceLine | null>(null);
  const appliedViewKey = useRef<number | null>(null);
  const overlayRefs = useRef<Map<string, ISeriesApi<"Line">>>(new Map());
  const digitsRef = useRef(digits);
  digitsRef.current = digits;
  const formingRef = useRef<ISeriesApi<"Candlestick"> | null>(null);
  const extraLinesRef = useRef<Map<string, IPriceLine>>(new Map());

  // Event handlers are registered once; these refs keep them pointing at current props.
  const barsRef = useRef<Bar[]>(bars);
  const timeframeRef = useRef<Timeframe | Mt5Timeframe>(timeframe);
  const followRef = useRef<boolean>(true);
  const followPropRef = useRef<boolean>(follow);
  const onNearStartRef = useRef(onNearStart);
  const onAnchorChangeRef = useRef(onAnchorChange);
  barsRef.current = bars;
  timeframeRef.current = timeframe;
  followPropRef.current = follow;
  onNearStartRef.current = onNearStart;
  onAnchorChangeRef.current = onAnchorChange;
  const mirrored = useRef(false);
  const onCrosshairTimeRef = useRef(onCrosshairTime);
  onCrosshairTimeRef.current = onCrosshairTime;

  const [hoverTime, setHoverTime] = useState<number | null>(null);
  const [chartApi, setChartApi] = useState<{ chart: IChartApi; candles: ISeriesApi<"Candlestick"> } | null>(null);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) {
      return;
    }

    const chart = createChart(el, {
      width: el.clientWidth,
      height: el.clientHeight,
      layout: { background: { color: paint("--bg") }, textColor: paint("--text-2"), fontSize: 12, fontFamily: "JetBrains Mono" },
      grid: { vertLines: { color: paint("--surface") }, horzLines: { color: paint("--surface") } },
      crosshair: { mode: CrosshairMode.Normal },
      rightPriceScale: { borderColor: paint("--border"), minimumWidth: PRICE_SCALE_WIDTH },
      timeScale: {
        borderColor: paint("--border"),
        timeVisible: true,
        secondsVisible: false,
        tickMarkFormatter: (time: Time) =>
          formatAxisTime(asEpoch(time), isIntraday(timeframeRef.current)),
      },
      localization: {
        timeFormatter: (time: Time) => formatIst(asEpoch(time), isIntraday(timeframeRef.current)),
      },
    });

    const candles = chart.addCandlestickSeries({
      upColor: paint("--up"),
      downColor: paint("--down"),
      wickUpColor: paint("--up"),
      wickDownColor: paint("--down"),
      borderVisible: false,
    });
    const formingSeries = chart.addCandlestickSeries({
      upColor: "transparent",
      downColor: "transparent",
      wickUpColor: paint("--up"),
      wickDownColor: paint("--down"),
      borderUpColor: paint("--up"),
      borderDownColor: paint("--down"),
      borderVisible: true,
      priceLineVisible: false,
      lastValueVisible: false,
    });
    const volume = chart.addHistogramSeries({
      priceFormat: { type: "volume" },
      priceScaleId: "",
    });
    volume.priceScale().applyOptions({ scaleMargins: { top: 0.8, bottom: 0 } });

    chart.subscribeCrosshairMove((param) => {
      setHoverTime(param.time === undefined ? null : asEpoch(param.time));
      // A crosshair set from another pane has a time but no pointer; only the pointer's own pane reports.
      if (param.time !== undefined && param.point === undefined) return;
      onCrosshairTimeRef.current?.(param.time === undefined ? null : asEpoch(param.time));
    });

    chart.timeScale().subscribeVisibleLogicalRangeChange((range: LogicalRange | null) => {
      const list = barsRef.current;
      if (!range || list.length === 0) {
        return;
      }
      followRef.current = range.to >= list.length - 1;
      if (range.from < NEAR_START_BARS) {
        onNearStartRef.current();
      }
      // Right edge, so a timeframe switch keeps the same end date.
      const right = Math.min(list.length - 1, Math.max(0, Math.round(range.to)));
      onAnchorChangeRef.current(list[right].time);
    });

    const observer = new ResizeObserver(() =>
      chart.applyOptions({ width: el.clientWidth, height: el.clientHeight }),
    );
    observer.observe(el);

    chartRef.current = chart;
    candlesRef.current = candles;
    formingRef.current = formingSeries;
    volumeRef.current = volume;
    setChartApi({ chart, candles });
    const overlays = overlayRefs.current;
    const extraLines = extraLinesRef.current;

    return () => {
      observer.disconnect();
      removeChart(chart);
      setChartApi(null);
      chartRef.current = null;
      candlesRef.current = null;
      formingRef.current = null;
      volumeRef.current = null;
      priceLineRef.current = null;
      extraLines.clear();
      appliedViewKey.current = null;
      overlays.clear();
    };
  }, []);

  useEffect(() => {
    const chart = chartRef.current;
    const candles = candlesRef.current;
    const volume = volumeRef.current;
    if (!chart || !candles || !volume) {
      return;
    }

    const scale = chart.timeScale();
    // Captured before the update: prepended history must not shift the user's view,
    // and the live edge is only followed if the user was already there.
    const previousRange = scale.getVisibleRange();
    const wasFollowing = followRef.current;

    candles.setData(
      bars.map((b) => ({ time: b.time, open: b.open, high: b.high, low: b.low, close: b.close })),
    );
    volume.setData(
      bars.map((b) => ({
        time: b.time,
        value: b.volume,
        color: paint(b.close >= b.open ? "--up" : "--down"),
      })),
    );

    const newest = bars[bars.length - 1];
    if (newest) {
      const color = paint(newest.close >= newest.open ? "--up" : "--down");
      if (priceLineRef.current) {
        priceLineRef.current.applyOptions({ price: newest.close, color });
      } else {
        priceLineRef.current = candles.createPriceLine({
          price: newest.close,
          color,
          lineWidth: 1,
          lineStyle: LineStyle.Dashed,
          axisLabelVisible: true,
          title: digitsRef.current === undefined ? "LTP" : "Last close",
        });
      }
    } else if (priceLineRef.current) {
      candles.removePriceLine(priceLineRef.current);
      priceLineRef.current = null;
    }

    if (appliedViewKey.current !== view.key) {
      appliedViewKey.current = view.key;
      applyView(chart, bars, view);
    } else if (followPropRef.current && wasFollowing) {
      scale.scrollToRealTime();
      followRef.current = true;
    } else if (previousRange) {
      scale.setVisibleRange(previousRange);
    }
  }, [bars, view, follow]);

  // Crosshair mirrored from another pane: show it at the bar at or before that time, or clear it.
  useEffect(() => {
    const chart = chartRef.current;
    const candles = candlesRef.current;
    if (!chart || !candles) return;
    if (syncTime === null) {
      if (mirrored.current) {
        chart.clearCrosshairPosition();
        mirrored.current = false;
      }
      return;
    }
    let bar: Bar | undefined;
    for (const b of bars) {
      if (b.time <= syncTime) bar = b;
      else break;
    }
    if (bar) {
      chart.setCrosshairPosition(bar.close, bar.time, candles);
      mirrored.current = true;
    } else if (mirrored.current) {
      chart.clearCrosshairPosition();
      mirrored.current = false;
    }
  }, [syncTime, bars]);

  // Signal markers. Declared after the data effect and re-applied on every bar update.
  useEffect(() => {
    const candles = candlesRef.current;
    if (!candles) {
      return;
    }
    candles.setMarkers(markers.map((m) => ({ ...m, color: paint(m.color), time: m.time as UTCTimestamp })));
  }, [markers, bars]);

  // Overlay lines on the price pane: created when enabled, removed when disabled.
  useEffect(() => {
    const chart = chartRef.current;
    if (!chart) {
      return;
    }
    const lines = overlayRefs.current;
    const wanted = new Set(overlays.map((o) => o.key));
    for (const [key, series] of lines) {
      if (!wanted.has(key)) {
        chart.removeSeries(series);
        lines.delete(key);
      }
    }
    for (const overlay of overlays) {
      let series = lines.get(overlay.key);
      if (!series) {
        series = chart.addLineSeries({
          color: paint(overlay.color),
          lineWidth: 1,
          lineStyle: overlay.dashed ? LineStyle.Dashed : LineStyle.Solid,
          title: overlay.title,
          priceLineVisible: false,
          lastValueVisible: false,
          crosshairMarkerVisible: false,
        });
        lines.set(overlay.key, series);
      }
      series.applyOptions({ lineStyle: overlay.dashed ? LineStyle.Dashed : LineStyle.Solid });
      series.setData(overlay.data);
    }
  }, [overlays]);

  // Prices of broker symbols carry their own number of digits.
  useEffect(() => {
    if (digits === undefined) return;
    const format = { type: "price" as const, precision: digits, minMove: 1 / 10 ** digits };
    candlesRef.current?.applyOptions({ priceFormat: format });
    formingRef.current?.applyOptions({ priceFormat: format });
  }, [digits, chartApi]);

  // The forming candle: its own hollow series, so it never mixes with the closed bars.
  useEffect(() => {
    const series = formingRef.current;
    if (!series) return;
    const last = bars[bars.length - 1];
    series.setData(forming && (!last || forming.time > last.time)
      ? [{ time: forming.time, open: forming.open, high: forming.high, low: forming.low, close: forming.close }]
      : []);
  }, [forming, bars]);

  // Extra price lines (bid and ask): created, moved or removed to match `priceLines`.
  useEffect(() => {
    const candles = candlesRef.current;
    if (!candles) return;
    const held = extraLinesRef.current;
    const wanted = new Set(priceLines.map((l) => l.key));
    for (const [key, line] of held) {
      if (!wanted.has(key)) {
        candles.removePriceLine(line);
        held.delete(key);
      }
    }
    for (const spec of priceLines) {
      const options = { price: spec.price, color: paint(spec.color), title: spec.title };
      const existing = held.get(spec.key);
      if (existing) existing.applyOptions(options);
      else held.set(spec.key, candles.createPriceLine({ ...options, lineWidth: 1, lineStyle: LineStyle.Dashed, axisLabelVisible: true }));
    }
  }, [priceLines, chartApi]);
  const intraday = isIntraday(timeframe);
  const current = legendAt(bars, null);
  const hovered = legendAt(bars, hoverTime);
  const hoveredBar = hoverTime === null ? undefined : bars.find((b) => b.time === hoverTime);
  const shown = (value: number, key: "open" | "high" | "low" | "close") => hoveredBar?.texts?.[key] ?? (digits === undefined ? formatPrice(value) : value.toFixed(digits));
  const currentClass = !current || current.changePct === null ? "" : current.changePct >= 0 ? "up" : "down";

  return (
    <div className="chart-wrap">
      <div className="chart-legend">
        {current ? (
          <>
            <span className="muted">{digits === undefined ? "LTP" : "Last close"}</span>
            <span className={currentClass}>{digits === undefined ? formatPrice(current.close) : (bars[bars.length - 1]?.texts?.close ?? current.close.toFixed(digits))}</span>
            <span className={currentClass}>{formatChange(current.changePct)}</span>
          </>
        ) : (
          <span className="muted">No bars</span>
        )}
        {hovered && (
          <>
            <span className="muted">{formatIst(hovered.time, intraday)}</span>
            {showUtc && <span className="muted">{istUtcText(hovered.time * 1000).utc}</span>}
            <span>O {shown(hovered.open, "open")}</span>
            <span>H {shown(hovered.high, "high")}</span>
            <span>L {shown(hovered.low, "low")}</span>
            <span>C {shown(hovered.close, "close")}</span>
            <span className="muted">Vol {formatVolume(hovered.volume)}</span>
          </>
        )}
      </div>
      <div ref={containerRef} className="chart-canvas" />
      <DrawingLayer host={containerRef.current} chart={chartApi?.chart ?? null} series={chartApi?.candles ?? null} bars={bars} drawings={drawings} tool={tool}
        selectedId={selectedDrawingId} replay={replay} onChange={onDrawingsChange} onSelect={onSelectDrawing} onToolChange={onToolChange} />
      {panes.map((pane) => (
        <IndicatorPane key={pane.id ?? pane.title} main={chartApi?.chart ?? null} pane={pane} bars={bars} timeframe={timeframe} />
      ))}
    </div>
  );
}


/** One oscillator pane: its own chart, kept in step with the price chart by logical range. */
function IndicatorPane({ main, pane, bars, timeframe }: { main: IChartApi | null; pane: PaneSpec; bars: Bar[]; timeframe: Timeframe | Mt5Timeframe }) {
  const holder = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const seriesRef = useRef<ISeriesApi<SeriesType>[]>([]);
  const timeframeRef = useRef(timeframe);
  timeframeRef.current = timeframe;
  const [ready, setReady] = useState(false);

  useEffect(() => {
    const el = holder.current;
    if (!main || !el) return;
    const chart = createChart(el, {
      width: el.clientWidth,
      height: el.clientHeight,
      layout: { background: { color: paint("--bg") }, textColor: paint("--text-2"), fontSize: 11, fontFamily: "JetBrains Mono" },
      grid: { vertLines: { color: paint("--surface") }, horzLines: { color: paint("--surface") } },
      crosshair: { mode: CrosshairMode.Normal },
      rightPriceScale: { borderColor: paint("--border"), minimumWidth: PRICE_SCALE_WIDTH },
      timeScale: {
        borderColor: paint("--border"),
        timeVisible: true,
        secondsVisible: false,
        tickMarkFormatter: (time: Time) => formatAxisTime(asEpoch(time), isIntraday(timeframeRef.current)),
      },
    });
    chartRef.current = chart;
    const sync = (range: LogicalRange | null) => {
      if (range) chart.timeScale().setVisibleLogicalRange(range);
    };
    main.timeScale().subscribeVisibleLogicalRangeChange(sync);
    const observer = new ResizeObserver(() => chart.applyOptions({ width: el.clientWidth, height: el.clientHeight }));
    observer.observe(el);
    setReady(true);
    return () => {
      observer.disconnect();
      try {
        main.timeScale().unsubscribeVisibleLogicalRangeChange(sync);
      } catch {
        // The price chart is removed first when the whole panel unmounts.
      }
      removeChart(chart);
      chartRef.current = null;
      seriesRef.current = [];
      setReady(false);
    };
  }, [main]);

  useEffect(() => {
    const chart = chartRef.current;
    if (!chart || !main || !ready) return;
    for (const series of seriesRef.current) chart.removeSeries(series);
    seriesRef.current = [];
    let firstLine: ISeriesApi<"Line"> | null = null;
    for (const line of pane.lines) {
      if (line.kind === "histogram") {
        const series = chart.addHistogramSeries({ priceLineVisible: false, lastValueVisible: false });
        series.setData(line.data.map((point) => ("color" in point && typeof point.color === "string" ? { ...point, color: paint(point.color) } : point)));
        seriesRef.current.push(series);
      } else {
        const series = chart.addLineSeries({
          color: paint(line.color), lineWidth: 1, title: line.title, priceLineVisible: false, lastValueVisible: true, crosshairMarkerVisible: false,
        });
        series.setData(line.data);
        seriesRef.current.push(series);
        firstLine ??= series;
      }
    }
    if (firstLine) {
      for (const level of pane.levels) {
        firstLine.createPriceLine({ price: level, color: paint("--border-strong"), lineWidth: 1, lineStyle: LineStyle.Dotted, axisLabelVisible: true, title: "" });
      }
    }
    const range = main.timeScale().getVisibleLogicalRange();
    if (range) chart.timeScale().setVisibleLogicalRange(range);
  }, [bars, pane, main, ready]);

  return (
    <div className="indicator-pane">
      <span className="pane-label">{pane.title}</span>
      <div ref={holder} className="pane-canvas" />
    </div>
  );
}