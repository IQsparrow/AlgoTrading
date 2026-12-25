import { useEffect, useRef } from "react";
import { LineStyle, LineType, type IChartApi, type IPriceLine, type ISeriesApi } from "lightweight-charts";
import type { FlowIndicatorBar, FlowProfile } from "../../api/orderflowFeed";
import { isChartAlive } from "../../lib/chartLifecycle";
import { drawnProfile, type Range } from "../../lib/flowProfile";
import { VolumeProfilePrimitive } from "../chart/volumeProfilePrimitive";
import { useThemeVersion } from "../chart/useThemeVersion";
import { barTime as at, candleData, epoch, ink, keepView, NOTHING_DRAWN, openFlowChart, paintFlowChart, type Drawn } from "./flowChart";

interface Props {
  label: string;
  bars: FlowIndicatorBar[];
  stepMs: number;
  profile: FlowProfile | null;
  digits: number;
  tick: number;
  rowSize: number;
  onRange: (range: Range) => void;
  onHover: (time: number | null) => void;
  /** A bar was pressed; its start in ms. */
  onPick: (time: number) => void;
}

interface Parts {
  chart: IChartApi;
  candles: ISeriesApi<"Candlestick">;
  vwap: ISeriesApi<"Line">;
  anchored: ISeriesApi<"Line">;
  poc: ISeriesApi<"Line">;
  profile: VolumeProfilePrimitive;
}

/** Candles with VWAP, anchored VWAP and developing POC, and the counted volume profile at the right (OF-803). */
export function ProfileChart({ label, bars, stepMs, profile, digits, tick, rowSize, onRange, onHover, onPick }: Props) {
  const box = useRef<HTMLDivElement>(null);
  const parts = useRef<Parts | null>(null);
  const drawn = useRef<Drawn>(NOTHING_DRAWN);
  const levels = useRef<IPriceLine[]>([]);
  const theme = useThemeVersion();
  const calls = useRef({ onRange, onHover, onPick });
  useEffect(() => { calls.current = { onRange, onHover, onPick }; });

  useEffect(() => {
    const el = box.current;
    if (el === null) return;
    const { chart, close } = openFlowChart(el);
    const line = { priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false } as const;
    const poc = chart.addLineSeries({ ...line, lineWidth: 2, lineType: LineType.WithSteps });
    const candles = chart.addCandlestickSeries({ borderVisible: false });
    const vwap = chart.addLineSeries({ ...line, lineWidth: 2 });
    const anchored = chart.addLineSeries({ ...line, lineWidth: 2, lineStyle: LineStyle.Dashed });
    const primitive = new VolumeProfilePrimitive({ row: ink("--muted"), value: ink("--text"), poc: ink("--wait") });
    candles.attachPrimitive(primitive);
    parts.current = { chart, candles, vwap, anchored, poc, profile: primitive };
    chart.timeScale().subscribeVisibleLogicalRangeChange((range) => { if (range !== null) calls.current.onRange({ from: range.from, to: range.to }); });
    chart.subscribeCrosshairMove((param) => calls.current.onHover(param.time === undefined ? null : epoch(param.time) * 1000));
    chart.subscribeClick((param) => { if (param.time !== undefined) calls.current.onPick(epoch(param.time) * 1000); });
    return () => {
      close();
      parts.current = null;
      levels.current = [];
      drawn.current = NOTHING_DRAWN;
    };
  }, []);

  useEffect(() => {
    const p = parts.current;
    if (p === null) return;
    const [text, muted, amber] = ["--text", "--muted", "--wait"].map(ink);
    paintFlowChart(p.chart, p.candles);
    p.vwap.applyOptions({ color: text });
    p.anchored.applyOptions({ color: text });
    p.poc.applyOptions({ color: amber });
    p.profile.setColours({ row: muted, value: text, poc: amber });
  }, [theme]);

  useEffect(() => {
    const priceFormat = { type: "price", precision: digits, minMove: tick } as const;
    const p = parts.current;
    p?.candles.applyOptions({ priceFormat });
  }, [digits, tick]);

  useEffect(() => {
    const p = parts.current;
    if (p === null) return;
    const before = drawn.current;
    const view = p.chart.timeScale().getVisibleLogicalRange();
    p.candles.setData(candleData(bars));
    const line = (value: (bar: FlowIndicatorBar) => number | null) => bars.map((bar) => { const v = value(bar); return v === null ? { time: at(bar) } : { time: at(bar), value: v }; });
    const number = (text: string | null) => (text === null ? null : Number(text));
    p.vwap.setData(line((bar) => number(bar.vwap)));
    p.anchored.setData(line((bar) => number(bar.anchored)));
    p.poc.setData(line((bar) => (bar.poc === null ? null : Number(bar.poc) + (rowSize - tick) / 2))); // the middle of its row
    drawn.current = { bars, stepMs };
    keepView(p.chart, view, before, drawn.current);
    // `theme` too: the colour of a partial bar is part of its data.
  }, [bars, stepMs, rowSize, tick, theme]);

  useEffect(() => {
    const p = parts.current;
    if (p === null) return;
    p.profile.setProfile(profile === null ? null : drawnProfile(profile));
    const wanted = profile === null || profile.poc === null ? [] : [
      { price: Number(profile.vah), title: "VAH", color: ink("--muted") },
      { price: Number(profile.poc) + (rowSize - tick) / 2, title: "POC", color: ink("--wait") },
      { price: Number(profile.val), title: "VAL", color: ink("--muted") },
    ];
    const made = wanted.map((level) => p.candles.createPriceLine({ ...level, lineWidth: 1, lineStyle: LineStyle.Dotted, axisLabelVisible: true }));
    levels.current = made;
    return () => { if (isChartAlive(p.chart)) made.forEach((level) => p.candles.removePriceLine(level)); };
  }, [profile, rowSize, tick, theme]);

  return <div className="of-heat of-profile" ref={box} role="img" aria-label={label} />;
}
