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
import { barChange, indexAtOrBefore, samePoints } from "../lib/chartData";
import { removeChart } from "../lib/chartLifecycle";
import { formatChartTime, type ChartZone } from "../lib/fx";
import { formatChange, formatPrice, formatVolume } from "../lib/market";
import { istUtcText } from "../lib/mt5Market";
import type { OverlayLine, PaneLine, PaneSpec } from "../lib/indicators";
import type { SignalMarker } from "../lib/signals";
import type { Drawing, DrawingTool } from "../lib/drawingsStore";
import { DrawingLayer } from "./DrawingLayer";
import { useThemeVersion } from "./chart/useThemeVersion";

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
/** Same price-axis width on every chart so their bars line up. */
const PRICE_SCALE_WIDTH = 72;

/** A colour token read from the page; anything that is not a token falls back to the text colour. */
function paint(color: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(color.startsWith("--") ? color : "--text").trim();
}

/** The chart's colours, read from the theme tokens (docs/30 section 3.6) each time the theme changes. */
function chartLook() {
  return {
    layout: { background: { color: paint("--chart") }, textColor: paint("--muted") },
    grid: { vertLines: { color: paint("--line") }, horzLines: { color: paint("--line") } },
    rightPriceScale: { borderColor: paint("--line-strong") },
    timeScale: { borderColor: paint("--line-strong") },
  };
}

function candleLook() {
  const up = paint("--up");
  const down = paint("--down");
  return { upColor: up, downColor: down, wickUpColor: up, wickDownColor: down };
}

function formingLook() {
  const up = paint("--up");
  const down = paint("--down");
  return { wickUpColor: up, wickDownColor: down, borderUpColor: up, borderDownColor: down };
}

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
  /** Time zone of the axis and the legend. IST unless a screen offers UTC. */
  zone?: ChartZone;
  /** Extra lines on the price pane, such as bid and ask. Leave empty while replaying. */
  priceLines?: PriceLineSpec[];
  /** A candle built from live quotes that has not closed: drawn hollow, apart from the closed bars. */
  forming?: Bar | null;
  /** Strategy signal markers on the candle series. */
  markers: SignalMarker[];
  /** Name of the last-price line and legend ("LTP", "Last close", "Mid"). */
  lastLabel?: string;
  /** Hide the volume histogram (sources without volume). */
  noVolume?: boolean;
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

const candleOf = (b: Bar) => ({ time: b.time, open: b.open, high: b.high, low: b.low, close: b.close });
const volumeOf = (b: Bar) => ({ time: b.time, value: b.volume, color: paint(b.close >= b.open ? "--up" : "--down") });

/** Axis and label formatting for the chosen zone. */
function timeText(zone: ChartZone) {
  return zone === "UTC"
    ? {
      axis: (time: number, intraday: boolean) => formatChartTime(time, "UTC", intraday ? "time" : "date"),
      label: (time: number, intraday: boolean) => `${formatChartTime(time, "UTC", intraday ? "full" : "date")} UTC`,
    }
    : { axis: formatAxisTime, label: formatIst };
}

/**
 * The one chart engine (docs/30 section 3.2): every chart in the app is drawn here. It is given bars and
 * settings and knows nothing about the market. A live change to the newest bar is drawn with
 * series.update(); the whole series is set only on first load, a new instrument or timeframe, an older page
 * or a replay step back. The chart is created once and follows the theme without a reload.
 */
export function ChartPanel({
  bars,
  timeframe,
  view,
  follow,
  overlays,
  panes,
  digits,
  showUtc = false,
  zone = "IST",
  priceLines = [],
  forming = null,
  markers,
  lastLabel,
  noVolume = false,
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
  const overlayRefs = useRef<Map<string, { series: ISeriesApi<"Line">; data: OverlayLine["data"] | undefined; color: string }>>(new Map());
  const formingRef = useRef<ISeriesApi<"Candlestick"> | null>(null);
  const formingTime = useRef<number | null>(null);
  const formingShown = useRef(false);
  const extraLinesRef = useRef<Map<string, IPriceLine>>(new Map());
  /** The bars the candle series holds now. */
  const drawn = useRef<Bar[]>([]);
  const label = lastLabel ?? (digits === undefined ? "LTP" : "Last close");

  // Event handlers are registered once; these refs keep them pointing at current props.
  const barsRef = useRef<Bar[]>(bars);
  const timeframeRef = useRef<Timeframe | Mt5Timeframe>(timeframe);
  const zoneRef = useRef<ChartZone>(zone);
  const followRef = useRef<boolean>(true);
  const followPropRef = useRef<boolean>(follow);
  const onNearStartRef = useRef(onNearStart);
  const onAnchorChangeRef = useRef(onAnchorChange);
  barsRef.current = bars;
  timeframeRef.current = timeframe;
  zoneRef.current = zone;
  followPropRef.current = follow;
  onNearStartRef.current = onNearStart;
  onAnchorChangeRef.current = onAnchorChange;
  const mirrored = useRef(false);
  const onCrosshairTimeRef = useRef(onCrosshairTime);
  onCrosshairTimeRef.current = onCrosshairTime;
  const labelRef = useRef(label);
  labelRef.current = label;

  const theme = useThemeVersion();
  const [hoverTime, setHoverTime] = useState<number | null>(null);
  const [chartApi, setChartApi] = useState<{ chart: IChartApi; candles: ISeriesApi<"Candlestick"> } | null>(null);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) {
      return;
    }
    const look = chartLook();
    const chart = createChart(el, {
      width: el.clientWidth,
      height: el.clientHeight,
      layout: { ...look.layout, fontSize: 12, fontFamily: "JetBrains Mono" },
      grid: look.grid,
      crosshair: { mode: CrosshairMode.Normal },
      rightPriceScale: { ...look.rightPriceScale, minimumWidth: PRICE_SCALE_WIDTH },
      timeScale: {
        ...look.timeScale,
        timeVisible: true,
        secondsVisible: false,
        tickMarkFormatter: (time: Time) => timeText(zoneRef.current).axis(asEpoch(time), isIntraday(timeframeRef.current)),
      },
      localization: {
        timeFormatter: (time: Time) => timeText(zoneRef.current).label(asEpoch(time), isIntraday(timeframeRef.current)),
      },
    });

    const candles = chart.addCandlestickSeries({ ...candleLook(), borderVisible: false });
    const formingSeries = chart.addCandlestickSeries({
      ...formingLook(),
      upColor: "transparent",
      downColor: "transparent",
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
    const overlayMap = overlayRefs.current;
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
      formingTime.current = null;
      formingShown.current = false;
      drawn.current = [];
      extraLines.clear();
      appliedViewKey.current = null;
      overlayMap.clear();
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

    const change = barChange(drawn.current, bars);
    drawn.current = bars;
    if (change.kind === "reset") {
      candles.setData(bars.map(candleOf));
      volume.setData(noVolume ? [] : bars.map(volumeOf));
      // A new series starts its forming candle afresh.
      if (formingTime.current !== null) {
        formingRef.current?.setData([]);
        formingTime.current = null;
        formingShown.current = false;
      }
    } else if (change.kind === "update") {
      for (const bar of change.bars) {
        candles.update(candleOf(bar));
        if (!noVolume) volume.update(volumeOf(bar));
      }
    }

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
          title: labelRef.current,
        });
      }
    } else if (priceLineRef.current) {
      candles.removePriceLine(priceLineRef.current);
      priceLineRef.current = null;
    }

    if (appliedViewKey.current !== view.key) {
      appliedViewKey.current = view.key;
      applyView(chart, bars, view);
    } else if (change.kind === "none") {
      return;
    } else if (followPropRef.current && wasFollowing) {
      scale.scrollToRealTime();
      followRef.current = true;
    } else if (change.kind === "reset" && previousRange) {
      scale.setVisibleRange(previousRange);
    }
    // `noVolume` is fixed for a chart's life.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [bars, view, follow, chartApi]);

  // The theme changed in Settings: every colour is read again and applied in place, with no reload.
  const appliedTheme = useRef(theme);
  useEffect(() => {
    const chart = chartRef.current;
    if (!chart || appliedTheme.current === theme) return;
    appliedTheme.current = theme;
    chart.applyOptions(chartLook());
    candlesRef.current?.applyOptions(candleLook());
    formingRef.current?.applyOptions(formingLook());
    if (!noVolume) volumeRef.current?.setData(drawn.current.map(volumeOf));
    const newest = drawn.current[drawn.current.length - 1];
    if (newest) priceLineRef.current?.applyOptions({ color: paint(newest.close >= newest.open ? "--up" : "--down") });
    for (const entry of overlayRefs.current.values()) entry.series.applyOptions({ color: paint(entry.color) });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [theme]);

  // The zone of the axis changed: new formatters make the chart draw its labels again.
  useEffect(() => {
    chartRef.current?.applyOptions({
      timeScale: { tickMarkFormatter: (time: Time) => timeText(zoneRef.current).axis(asEpoch(time), isIntraday(timeframeRef.current)) },
      localization: { timeFormatter: (time: Time) => timeText(zoneRef.current).label(asEpoch(time), isIntraday(timeframeRef.current)) },
    });
  }, [zone, chartApi]);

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
    const bar = bars[indexAtOrBefore(bars, syncTime)];
    if (bar) {
      chart.setCrosshairPosition(bar.close, bar.time, candles);
      mirrored.current = true;
    } else if (mirrored.current) {
      chart.clearCrosshairPosition();
      mirrored.current = false;
    }
  }, [syncTime, bars]);

  // Signal markers: set again only when they or the theme change.
  useEffect(() => {
    const candles = candlesRef.current;
    if (!candles) {
      return;
    }
    candles.setMarkers(markers.map((m) => ({ ...m, color: paint(m.color), time: m.time as UTCTimestamp })));
  }, [markers, chartApi, theme]);

  // Overlay lines on the price pane: created when enabled, removed when disabled, set only when their points change.
  useEffect(() => {
    const chart = chartRef.current;
    if (!chart) {
      return;
    }
    const lines = overlayRefs.current;
    const wanted = new Set(overlays.map((o) => o.key));
    for (const [key, entry] of lines) {
      if (!wanted.has(key)) {
        chart.removeSeries(entry.series);
        lines.delete(key);
      }
    }
    for (const overlay of overlays) {
      let entry = lines.get(overlay.key);
      if (!entry) {
        const series = chart.addLineSeries({
          color: paint(overlay.color),
          lineWidth: 1,
          lineStyle: overlay.dashed ? LineStyle.Dashed : LineStyle.Solid,
          title: overlay.title,
          priceLineVisible: false,
          lastValueVisible: false,
          crosshairMarkerVisible: false,
        });
        entry = { series, data: undefined, color: overlay.color };
        lines.set(overlay.key, entry);
      } else {
        entry.series.applyOptions({ lineStyle: overlay.dashed ? LineStyle.Dashed : LineStyle.Solid });
      }
      if (!samePoints(entry.data, overlay.data)) {
        entry.series.setData(overlay.data);
        entry.data = overlay.data;
      }
    }
  }, [overlays, chartApi]);

  // Prices of broker symbols carry their own number of digits.
  useEffect(() => {
    if (digits === undefined) return;
    const format = { type: "price" as const, precision: digits, minMove: 1 / 10 ** digits };
    candlesRef.current?.applyOptions({ priceFormat: format });
    formingRef.current?.applyOptions({ priceFormat: format });
  }, [digits, chartApi]);

  // The forming candle: its own hollow series, so it never mixes with the closed bars. A tick moves it with
  // update(); when a new bar starts, the old one becomes empty space and the new one is appended.
  useEffect(() => {
    const series = formingRef.current;
    if (!series) return;
    const last = bars[bars.length - 1];
    const show = forming && (!last || forming.time > last.time) ? forming : null;
    const before = formingTime.current;
    if (show) {
      if (before !== null && show.time < before) {
        series.setData([candleOf(show)]);
      } else {
        if (before !== null && show.time > before && formingShown.current) series.update({ time: before as UTCTimestamp });
        series.update(candleOf(show));
      }
      formingTime.current = show.time;
      formingShown.current = true;
    } else if (before !== null && formingShown.current) {
      series.update({ time: before as UTCTimestamp });
      formingShown.current = false;
    }
  }, [forming, bars, chartApi]);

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
  }, [priceLines, chartApi, theme]);

  const intraday = isIntraday(timeframe);
  const text = timeText(zone);
  const lastIndex = bars.length - 1;
  const current = lastIndex >= 0 ? bars[lastIndex] : undefined;
  const previous = lastIndex >= 1 ? bars[lastIndex - 1] : undefined;
  const changePct = current && previous && previous.close !== 0 ? ((current.close - previous.close) / previous.close) * 100 : null;
  const hoverIndex = hoverTime === null ? -1 : indexAtOrBefore(bars, hoverTime);
  const hoveredBar = hoverIndex >= 0 && bars[hoverIndex].time === hoverTime ? bars[hoverIndex] : undefined;
  const hovered = hoveredBar ?? (hoverTime === null ? current : undefined);
  const price = (value: number) => (digits === undefined ? formatPrice(value) : value.toFixed(digits));
  const shown = (value: number, key: "open" | "high" | "low" | "close") => hovered?.texts?.[key] ?? price(value);
  const currentClass = changePct === null ? "" : changePct >= 0 ? "up" : "down";

  return (
    <div className="chart-wrap">
      <div className="chart-legend">
        {current ? (
          <>
            <span className="muted">{label}</span>
            <span className={currentClass}>{current.texts?.close ?? (digits === undefined ? formatPrice(current.close) : current.close.toFixed(digits))}</span>
            <span className={currentClass}>{formatChange(changePct)}</span>
          </>
        ) : (
          <span className="muted">No bars</span>
        )}
        {hovered && (
          <>
            <span className="muted">{text.label(hovered.time, intraday)}</span>
            {showUtc && <span className="muted">{istUtcText(hovered.time * 1000).utc}</span>}
            <span>O {shown(hovered.open, "open")}</span>
            <span>H {shown(hovered.high, "high")}</span>
            <span>L {shown(hovered.low, "low")}</span>
            <span>C {shown(hovered.close, "close")}</span>
            {!noVolume && <span className="muted">Vol {formatVolume(hovered.volume)}</span>}
          </>
        )}
      </div>
      <div ref={containerRef} className="chart-canvas" />
      <DrawingLayer host={containerRef.current} chart={chartApi?.chart ?? null} series={chartApi?.candles ?? null} bars={bars} drawings={drawings} tool={tool}
        selectedId={selectedDrawingId} replay={replay} onChange={onDrawingsChange} onSelect={onSelectDrawing} onToolChange={onToolChange} />
      {panes.map((pane) => (
        <IndicatorPane key={pane.id ?? pane.title} main={chartApi?.chart ?? null} pane={pane} timeframe={timeframe} zone={zone} theme={theme} />
      ))}
    </div>
  );
}

const lineKey = (line: PaneLine) => `${line.kind}:${line.key}`;

/**
 * One oscillator pane: its own chart, kept in step with the price chart by logical range. Its series are
 * kept by key and set only when their points change, so a new bar never deletes and re-adds the pane.
 */
function IndicatorPane({ main, pane, timeframe, zone, theme }: { main: IChartApi | null; pane: PaneSpec; timeframe: Timeframe | Mt5Timeframe; zone: ChartZone; theme: number }) {
  const holder = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const seriesRef = useRef<Map<string, { series: ISeriesApi<SeriesType>; data: unknown[]; color?: string }>>(new Map());
  const levelsRef = useRef<{ owner: ISeriesApi<SeriesType>; lines: IPriceLine[]; signature: string } | null>(null);
  const timeframeRef = useRef(timeframe);
  timeframeRef.current = timeframe;
  const zoneRef = useRef(zone);
  zoneRef.current = zone;
  const [ready, setReady] = useState(false);

  useEffect(() => {
    const el = holder.current;
    if (!main || !el) return;
    const look = chartLook();
    const chart = createChart(el, {
      width: el.clientWidth,
      height: el.clientHeight,
      layout: { ...look.layout, fontSize: 11, fontFamily: "JetBrains Mono" },
      grid: look.grid,
      crosshair: { mode: CrosshairMode.Normal },
      rightPriceScale: { ...look.rightPriceScale, minimumWidth: PRICE_SCALE_WIDTH },
      timeScale: {
        ...look.timeScale,
        timeVisible: true,
        secondsVisible: false,
        tickMarkFormatter: (time: Time) => timeText(zoneRef.current).axis(asEpoch(time), isIntraday(timeframeRef.current)),
      },
    });
    chartRef.current = chart;
    const sync = (range: LogicalRange | null) => {
      if (range) chart.timeScale().setVisibleLogicalRange(range);
    };
    main.timeScale().subscribeVisibleLogicalRangeChange(sync);
    const observer = new ResizeObserver(() => chart.applyOptions({ width: el.clientWidth, height: el.clientHeight }));
    observer.observe(el);
    const held = seriesRef.current;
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
      held.clear();
      levelsRef.current = null;
      setReady(false);
    };
  }, [main]);

  useEffect(() => {
    const chart = chartRef.current;
    if (!chart || !main || !ready) return;
    const held = seriesRef.current;
    const wanted = new Set(pane.lines.map(lineKey));
    for (const [key, entry] of held) {
      if (!wanted.has(key)) {
        if (levelsRef.current?.owner === entry.series) levelsRef.current = null;
        chart.removeSeries(entry.series);
        held.delete(key);
      }
    }
    let firstLine: ISeriesApi<SeriesType> | null = null;
    for (const line of pane.lines) {
      const key = lineKey(line);
      let entry = held.get(key);
      if (!entry) {
        const series = line.kind === "histogram"
          ? chart.addHistogramSeries({ priceLineVisible: false, lastValueVisible: false })
          : chart.addLineSeries({ color: paint(line.color), lineWidth: 1, title: line.title, priceLineVisible: false, lastValueVisible: true, crosshairMarkerVisible: false });
        entry = { series, data: [], color: line.kind === "line" ? line.color : undefined };
        held.set(key, entry);
      }
      const data = line.kind === "histogram"
        ? line.data.map((point) => ("color" in point && typeof point.color === "string" ? { ...point, color: paint(point.color) } : point))
        : line.data;
      if (!samePoints(entry.data as typeof data, data)) {
        entry.series.setData(data);
        entry.data = data;
      }
      if (line.kind === "line") firstLine ??= entry.series;
    }
    const signature = pane.levels.join(",");
    if (firstLine && (levelsRef.current?.owner !== firstLine || levelsRef.current.signature !== signature)) {
      if (levelsRef.current) for (const level of levelsRef.current.lines) levelsRef.current.owner.removePriceLine(level);
      const lines = pane.levels.map((level) => firstLine.createPriceLine({ price: level, color: paint("--line-strong"), lineWidth: 1, lineStyle: LineStyle.Dotted, axisLabelVisible: true, title: "" }));
      levelsRef.current = { owner: firstLine, lines, signature };
    }
    const range = main.timeScale().getVisibleLogicalRange();
    if (range) chart.timeScale().setVisibleLogicalRange(range);
  }, [pane, main, ready]);

  // The theme changed: colours of the pane chart, its lines and its levels follow.
  const appliedTheme = useRef(theme);
  useEffect(() => {
    const chart = chartRef.current;
    if (!chart || appliedTheme.current === theme) return;
    appliedTheme.current = theme;
    chart.applyOptions(chartLook());
    for (const entry of seriesRef.current.values()) if (entry.color) entry.series.applyOptions({ color: paint(entry.color) });
    for (const level of levelsRef.current?.lines ?? []) level.applyOptions({ color: paint("--line-strong") });
  }, [theme]);

  return (
    <div className="indicator-pane">
      <span className="pane-label">{pane.title}</span>
      <div ref={holder} className="pane-canvas" />
    </div>
  );
}
