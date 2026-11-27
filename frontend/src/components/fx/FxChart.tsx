import { useEffect, useRef } from "react";
import { createChart, LineStyle, type IChartApi, type IPriceLine, type ISeriesApi } from "lightweight-charts";
import type { FxBar } from "../../lib/fx";
import { cssColor } from "../../lib/theme";

interface Props {
  bars: FxBar[];
  /** Latest bid and ask, drawn as lines. Numbers are for drawing only. */
  bid: number | null;
  ask: number | null;
  precision: number;
  label: string;
}

/** Mid-price candles with the latest bid and ask as lines. Times on the axis are UTC. */
export function FxChart({ bars, bid, ask, precision, label }: Props) {
  const holder = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const seriesRef = useRef<ISeriesApi<"Candlestick"> | null>(null);
  const linesRef = useRef<IPriceLine[]>([]);

  useEffect(() => {
    const el = holder.current;
    if (!el) return;
    const chart = createChart(el, {
      width: el.clientWidth,
      height: el.clientHeight,
      layout: { background: { color: cssColor("--bg") }, textColor: cssColor("--text-2"), fontSize: 12, fontFamily: "IBM Plex Mono" },
      grid: { vertLines: { color: cssColor("--surface") }, horzLines: { color: cssColor("--surface") } },
      rightPriceScale: { borderColor: cssColor("--border") },
      timeScale: { borderColor: cssColor("--border"), timeVisible: true, secondsVisible: false },
    });
    const series = chart.addCandlestickSeries({
      upColor: cssColor("--up"), downColor: cssColor("--down"), wickUpColor: cssColor("--up"), wickDownColor: cssColor("--down"), borderVisible: false,
    });
    const observer = new ResizeObserver(() => chart.applyOptions({ width: el.clientWidth, height: el.clientHeight }));
    observer.observe(el);
    chartRef.current = chart;
    seriesRef.current = series;
    return () => {
      observer.disconnect();
      chart.remove();
      chartRef.current = null;
      seriesRef.current = null;
      linesRef.current = [];
    };
  }, []);

  useEffect(() => {
    const series = seriesRef.current;
    if (!series) return;
    series.applyOptions({ priceFormat: { type: "price", precision, minMove: 1 / 10 ** precision } });
    series.setData(bars);
    chartRef.current?.timeScale().fitContent();
  }, [bars, precision]);

  useEffect(() => {
    const series = seriesRef.current;
    if (!series) return;
    for (const line of linesRef.current) series.removePriceLine(line);
    linesRef.current = [];
    const add = (price: number | null, title: string, color: string) => {
      if (price === null || !Number.isFinite(price)) return;
      linesRef.current.push(series.createPriceLine({ price, title, color, lineStyle: LineStyle.Dashed, lineWidth: 1, axisLabelVisible: true }));
    };
    add(ask, "Ask", cssColor("--down"));
    add(bid, "Bid", cssColor("--up"));
  }, [bid, ask, bars]);

  return <div ref={holder} className="fx-chart" role="img" aria-label={label} />;
}
