import { useCallback, useMemo, useState } from "react";
import type { FeedInstrument } from "../../api/orderflowFeed";
import { openHeatmap } from "../../api/orderflowSocket";
import type { ScaleKind } from "../../lib/flowHeatmap";
import { stopsOf, type Palette, type TradeMarks } from "../../lib/flowHeatmapDraw";
import { formatMoney } from "../../lib/format";
import { istClock, istDay } from "../../lib/orderflow";
import { DataTable } from "../ui/DataTable";
import { InlineNote } from "../ui/InlineNote";
import { SelectField } from "../ui/SelectField";
import { HeatButtons } from "./HeatButtons";
import { useHeatChart, type HeatLook } from "./useHeatChart";

const ROWS = [1, 2, 5, 10, 20, 50, 100];
const MINUTES = [5, 15, 30, 60];
const SCALES: { value: ScaleKind; label: string }[] = [
  { value: "p99", label: "Even, top 1% strongest" },
  { value: "p95", label: "Even, top 5% strongest" },
  { value: "log", label: "Logarithmic" },
];
const PALETTES: { value: Palette; label: string }[] = [{ value: "amber", label: "Amber" }, { value: "grey", label: "Grey" }];
const MARKS: { value: TradeMarks; label: string }[] = [{ value: "all", label: "All" }, { value: "large", label: "Large only" }, { value: "off", label: "Hidden" }];
const START_ROWS = 80;

const SIDE = { bid: "Bid", ask: "Ask", both: "Bid and ask" };

/** Resting orders by second and price, with the trades on top (OF-403). Drawn only when something changed. */
export function HeatmapTab({ instrument, replay }: { instrument: FeedInstrument; replay?: string }) {
  const tick = Number(instrument.tick_size);
  const step = Number(instrument.step_size);
  const [row, setRow] = useState(5);
  const [minutes, setMinutes] = useState(15);
  const [scaleKind, setScaleKind] = useState<ScaleKind>("p99");
  const [palette, setPalette] = useState<Palette>("amber");
  const [marks, setMarks] = useState<TradeMarks>("all");

  const digits = instrument.tick_size.split(".")[1]?.length ?? 0;
  const priceText = useCallback((ticks: number) => (ticks * tick).toFixed(digits), [tick, digits]);
  const qtyText = (steps: number) => (steps * step).toLocaleString("en-US", { maximumFractionDigits: steps * step >= 100 ? 0 : 3 });
  const rowText = (from: number, to: number) => (from === to ? formatMoney(priceText(from)) : `${formatMoney(priceText(from))} to ${formatMoney(priceText(to))}`);

  const { instrument_id } = instrument;
  const open = useCallback<Parameters<typeof useHeatChart>[0]["open"]>((onPart, onLink) => openHeatmap(instrument_id, { row, minutes }, onPart, onLink, replay), [instrument_id, row, minutes, replay]);
  const look = useMemo<HeatLook>(() => ({ scale: scaleKind, stops: (c) => stopsOf(palette, c), marks }), [scaleKind, palette, marks]);
  const chart = useHeatChart({ open, row, minutes, startRows: START_ROWS, look, priceText });
  const { box, canvas, handlers, link, shown, reading } = chart;
  const save = () => chart.save(
    (stamp) => `${replay ? "Replay: " : ""}${instrument.simulated ? "SIMULATED " : ""}${instrument.symbol} on ${instrument.venue}, resting orders, rows of ${priceText(row)}, ${istDay(stamp)} ${istClock(stamp, true)} IST`,
    `heatmap-${instrument.symbol}`,
  );

  const base = instrument.base_asset;
  const ramp = useMemo(() => (palette === "amber" ? "var(--chart), var(--wait), var(--text)" : "var(--chart), var(--muted), var(--text)"), [palette]);
  return (
    <>
      <section className="flow-panel" aria-label="Heatmap">
        <header className="flow-panel-head of-controls">
          <h3>Resting orders and trades</h3>
          <SelectField label="Price row" value={String(row)} onValueChange={(v) => setRow(Number(v))} options={ROWS.map((r) => ({ value: String(r), label: priceText(r) }))} />
          <SelectField label="History" value={String(minutes)} onValueChange={(v) => setMinutes(Number(v))} options={MINUTES.map((m) => ({ value: String(m), label: `${m} minutes` }))} />
          <SelectField label="Colour scale" value={scaleKind} onValueChange={(v) => setScaleKind(v as ScaleKind)} options={SCALES} />
          <SelectField label="Colour" value={palette} onValueChange={(v) => setPalette(v as Palette)} options={PALETTES} />
          <SelectField label="Trades" value={marks} onValueChange={(v) => setMarks(v as TradeMarks)} options={MARKS} />
        </header>
        {link.text !== "" && <InlineNote tone="warn" text={link.text} />}
        <div className="of-heat-bar">
          <p className="of-readout ui-number" aria-live="off">
            {reading === null ? <span>{shown === null ? "Waiting for the first second…" : "Point at or touch the chart to read a cell."}</span> : (
              <>
                <span>{istClock(new Date(reading.t).toISOString(), true)} IST</span>
                <span>{rowText(reading.from, reading.to)}</span>
                <span>{reading.qty === null ? "Unknown" : `${reading.side === null ? "" : SIDE[reading.side]} ${qtyText(reading.qty)} ${base} resting`}</span>
                {reading.buy > 0 && <span>Bought <b className="up">{qtyText(reading.buy)}</b></span>}
                {reading.sell > 0 && <span>Sold <b className="down">{qtyText(reading.sell)}</b></span>}
              </>
            )}
          </p>
          <HeatButtons chart={chart} replay={replay !== undefined} onSave={save} />
        </div>
        <div className="of-heat" ref={box}>
          <canvas ref={canvas} tabIndex={0} role="img"
            aria-label={`Heatmap of resting orders of ${instrument.symbol} by second and price${shown === null ? "" : `, ${shown.seconds} seconds loaded`}. Arrow keys move it, plus and minus zoom.`} {...handlers} />
        </div>
        <div className="of-heat-key">
          <span>0</span><i className="of-heat-ramp" style={{ background: `linear-gradient(to right, ${ramp})` }} /><span>{shown === null ? "–" : `${qtyText(shown.scale.high)} ${base} or more resting`}</span>
          <span><i className="of-heat-unknown" />Unknown</span>
          <span><i className="of-heat-dot is-up" />Bought</span>
          <span><i className="of-heat-dot is-down" />Sold</span>
        </div>
        <p className="ui-field-hint">
          Each column is the order book at the end of one second. The two thin lines are the best bid and ask. Striped areas were not covered by the feed: they are unknown, not empty.
          Orders can be withdrawn at any moment, and this data does not show who placed them.
        </p>
      </section>
      {shown !== null && (
        <section className="flow-panel" aria-label="Largest resting rows">
          <header className="flow-panel-head"><h3>Largest resting rows now</h3><span className="ui-field-hint">{istClock(new Date(shown.at).toISOString(), true)} IST</span></header>
          <DataTable label="List of the largest rows" dense rows={shown.rows} rowKey={(r) => String(r.from)} emptyMessage="Nothing rests in the known range." columns={[
            { key: "side", label: "Side", render: (r) => <span className={r.side === "bid" ? "up" : r.side === "ask" ? "down" : ""}>{SIDE[r.side]}</span> },
            { key: "price", label: "Price", numeric: true, render: (r) => rowText(r.from, r.to) },
            { key: "qty", label: `Quantity (${base})`, numeric: true, render: (r) => qtyText(r.qty) },
            { key: "away", label: "From the middle price", numeric: true, render: (r) => `${r.distance > 0 ? "+" : r.distance < 0 ? "−" : ""}${priceText(Math.round(Math.abs(r.distance)))}` },
          ]} />
        </section>
      )}
    </>
  );
}
