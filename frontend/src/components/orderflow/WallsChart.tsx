import { useEffect, useRef } from "react";
import type { IChartApi, ISeriesApi } from "lightweight-charts";
import type { StructureBar } from "../../api/orderflowWalls";
import type { FlowMarks } from "../../lib/flowMarks";
import { FlowMarksPrimitive } from "../chart/flowMarksPrimitive";
import { useThemeVersion } from "../chart/useThemeVersion";
import { candleData, ink, keepView, NOTHING_DRAWN, openFlowChart, paintFlowChart, type Drawn } from "./flowChart";

const colours = () => ({ up: ink("--up"), down: ink("--down"), muted: ink("--muted"), text: ink("--text"), amber: ink("--wait") });

/** Candles with walls, price gaps and structure over them (OF-903). */
export function WallsChart({ label, bars, stepMs, marks, digits, tick }: { label: string; bars: StructureBar[]; stepMs: number; marks: FlowMarks; digits: number; tick: number }) {
  const box = useRef<HTMLDivElement>(null);
  const parts = useRef<{ chart: IChartApi; candles: ISeriesApi<"Candlestick">; marks: FlowMarksPrimitive } | null>(null);
  const drawn = useRef<Drawn>(NOTHING_DRAWN);
  const theme = useThemeVersion();

  useEffect(() => {
    if (box.current === null) return;
    const { chart, close } = openFlowChart(box.current);
    const candles = chart.addCandlestickSeries({ borderVisible: false });
    const primitive = new FlowMarksPrimitive(colours());
    candles.attachPrimitive(primitive);
    parts.current = { chart, candles, marks: primitive };
    return () => {
      close();
      parts.current = null;
      drawn.current = NOTHING_DRAWN;
    };
  }, []);

  useEffect(() => {
    const p = parts.current;
    if (p === null) return;
    paintFlowChart(p.chart, p.candles);
    p.marks.setColours(colours());
  }, [theme]);

  useEffect(() => { parts.current?.candles.applyOptions({ priceFormat: { type: "price", precision: digits, minMove: tick } }); }, [digits, tick]);

  useEffect(() => {
    const p = parts.current;
    if (p === null) return;
    const before = drawn.current;
    const view = p.chart.timeScale().getVisibleLogicalRange();
    p.candles.setData(candleData(bars));
    drawn.current = { bars, stepMs };
    keepView(p.chart, view, before, drawn.current);
    // `theme` too: the colour of a partial bar is part of its data.
  }, [bars, stepMs, theme]);

  useEffect(() => {
    parts.current?.marks.setMarks(marks, bars.length === 0 ? 0 : Date.parse(bars[0].time), stepMs, bars.length);
  }, [marks, bars, stepMs]);

  return <div className="of-heat of-profile" ref={box} role="img" aria-label={label} />;
}
