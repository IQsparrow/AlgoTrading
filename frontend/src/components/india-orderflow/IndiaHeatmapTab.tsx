import { useCallback, useMemo, useState } from "react";
import { openIndiaHeatmap, type IndiaContract, type IndiaHeatMessage } from "../../api/indiaOrderflow";
import type { ScaleKind } from "../../lib/flowHeatmap";
import { rgbOf, stopsOf, type Palette } from "../../lib/flowHeatmapDraw";
import { formatMoney } from "../../lib/format";
import { indiaOverlay } from "../../lib/indiaHeatmap";
import { QUALITY, contractName } from "../../lib/indiaOrderflow";
import { istClock, istDay } from "../../lib/orderflow";
import { HeatButtons } from "../orderflow/HeatButtons";
import { useHeatChart, type HeatLook } from "../orderflow/useHeatChart";
import { DataTable } from "../ui/DataTable";
import { FormField } from "../ui/FormField";
import { InlineNote } from "../ui/InlineNote";
import { SelectField } from "../ui/SelectField";
import { StatusPill } from "../ui/StatusPill";

const ROWS = [1, 2, 5, 10, 20, 50, 100];
const FEW_LEVELS = 20;
const MINUTES = [5, 15, 30, 60];
const SCALES: { value: ScaleKind; label: string }[] = [
  { value: "p99", label: "Even, top 1% strongest" },
  { value: "p95", label: "Even, top 5% strongest" },
  { value: "log", label: "Logarithmic" },
];
type Colouring = Palette | "sides";
const COLOURS: { value: Colouring; label: string }[] = [{ value: "sides", label: "Bids and asks" }, { value: "amber", label: "Amber" }, { value: "grey", label: "Grey" }];
const RAMPS: Record<Colouring, string[]> = { sides: ["--up", "--down"], amber: ["--wait"], grey: ["--muted"] };
const CANDLES = [{ value: "0", label: "Hidden" }, { value: "1", label: "1 minute" }, { value: "5", label: "5 minutes" }];
const SIDE = { bid: "Bid", ask: "Ask", both: "Bid and ask" };

/** Visible resting orders of one Indian contract by second and price (IOF-016), as far as the feed shows them. From memory: it begins when the feed starts. */
export function IndiaHeatmapTab({ contract, simulated }: { contract: IndiaContract; simulated: boolean }) {
  const few = contract.depth_levels < FEW_LEVELS;
  const [row, setRow] = useState(few ? 1 : 5);
  const [minutes, setMinutes] = useState(15);
  const [scale, setScale] = useState<ScaleKind>("p99");
  const [colouring, setColouring] = useState<Colouring>("sides");
  const [candles, setCandles] = useState("0");
  const [least, setLeast] = useState("");
  const [state, setState] = useState<Pick<IndiaHeatMessage, "status" | "reason"> | null>(null);

  const tick = Number(contract.tick_size);
  const digits = contract.tick_size.split(".")[1]?.replace(/0+$/, "").length ?? 0;
  const priceText = useCallback((ticks: number) => (ticks * tick).toFixed(digits), [tick, digits]);
  const price = (ticks: number) => formatMoney(priceText(ticks), digits);
  const rowText = (from: number, to: number) => (from === to ? price(from) : `${price(from)} to ${price(to)}`);
  const qty = (value: number) => value.toLocaleString("en-IN");
  const lots = (value: number) => (value / contract.lot_size).toLocaleString("en-IN", { maximumFractionDigits: 1 });
  const name = contractName(contract);

  const open = useCallback<Parameters<typeof useHeatChart>[0]["open"]>((onPart, onLink) => openIndiaHeatmap(contract.id, { row, minutes }, (message) => {
    setState((old) => (old?.status === message.status && old.reason === message.reason ? old : { status: message.status, reason: message.reason }));
    onPart(message);
  }, (next) => {
    if (!next.connected) setState(null);
    onLink(next);
  }), [contract.id, row, minutes]);
  const look = useMemo<HeatLook>(() => ({
    scale,
    stops: (c) => (colouring === "sides" ? [rgbOf(c.empty), rgbOf(c.up)] : stopsOf(colouring, c)),
    asks: colouring === "sides" ? (c) => [rgbOf(c.empty), rgbOf(c.down)] : undefined,
    marks: "off", // the feed does not say who bought or sold
    least: Math.max(0, Number(least) || 0),
    overlay: indiaOverlay(Number(candles)),
  }), [scale, colouring, least, candles]);
  const chart = useHeatChart({ open, row, minutes, startRows: few ? 40 : 80, look, priceText });
  const { shown, reading, link } = chart;
  const column = reading === null || reading.qty === null ? null : reading;
  const quality = state === null ? null : state.status === "STOPPED" ? { text: "Stopped", tone: "grey" as const } : QUALITY[state.status];
  const save = () => chart.save(
    (stamp) => `${simulated ? "SIMULATED " : ""}${name}, visible orders (best ${contract.depth_levels} prices a side), rows of ${priceText(row)}, ${istDay(stamp)} ${istClock(stamp, true)} IST`,
    `heatmap-${name.replace(/[^A-Za-z0-9]+/g, "-")}`,
  );

  return (
    <>
      <section className="flow-panel" aria-label="Heatmap">
        <header className="flow-panel-head of-controls">
          <h3>Visible depth</h3>
          <SelectField label="Price row" value={String(row)} onValueChange={(v) => setRow(Number(v))} options={ROWS.filter((r) => !few || r <= 5).map((r) => ({ value: String(r), label: priceText(r) }))} />
          <SelectField label="History" value={String(minutes)} onValueChange={(v) => setMinutes(Number(v))} options={MINUTES.filter((m) => m <= contract.heatmap_minutes).map((m) => ({ value: String(m), label: `${m} minutes` }))} />
          <SelectField label="Colour scale" value={scale} onValueChange={(v) => setScale(v as ScaleKind)} options={SCALES} />
          <SelectField label="Colour" value={colouring} onValueChange={(v) => setColouring(v as Colouring)} options={COLOURS} />
          <SelectField label="Candles" value={candles} onValueChange={setCandles} options={CANDLES} />
          <FormField label="Hide below" type="number" min={0} inputMode="numeric" placeholder="Quantity" value={least} onValueChange={setLeast} />
        </header>
        {link.text !== "" && <InlineNote tone="warn" text={link.text} />}
        <div className="flow-panel-head">
          {quality !== null && <StatusPill tone={quality.tone}>{quality.text}</StatusPill>}
          <span className="ui-field-hint">{`Visible depth heatmap — limited to the provider's available market-depth levels: the best ${contract.depth_levels} prices a side${state?.reason ? ` · ${state.reason}` : ""}`}</span>
        </div>
        <div className="of-heat-bar">
          <p className="of-readout ui-number" aria-live="off">
            {reading === null ? <span>{shown === null ? "Waiting for the first second…" : "Point at or touch the chart to read a cell."}</span> : (
              <>
                <span>{istClock(new Date(reading.t).toISOString(), true)} IST</span>
                <span>{rowText(reading.from, reading.to)}</span>
                <span>{column === null || column.qty === null ? "Unknown" : `${column.side === null || column.qty === 0 ? "" : `${SIDE[column.side]} `}${qty(column.qty)} resting (${lots(column.qty)} lots)`}</span>
                {reading.stale && <span>Quiet: may be old</span>}
              </>
            )}
          </p>
          <HeatButtons chart={chart} onSave={save} />
        </div>
        <div className="of-heat" ref={chart.box}>
          <canvas ref={chart.canvas} tabIndex={0} role="img"
            aria-label={`Heatmap of the visible orders of ${name} by second and price${shown === null ? "" : `, ${shown.seconds} seconds loaded`}. Arrow keys move it, plus and minus zoom.`} {...chart.handlers} />
        </div>
        <div className="of-heat-key of-profile-key">
          {RAMPS[colouring].map((colour, i) => (
            <span key={colour}>{colouring === "sides" ? (i === 0 ? "Bids" : "Asks") : "0"}<i className="of-heat-ramp" style={{ background: `linear-gradient(to right, var(--chart), var(${colour})${colouring === "sides" ? "" : ", var(--text)"})` }} /></span>
          ))}
          <span>{shown === null ? "–" : `Strongest: ${qty(Math.round(shown.scale.high))} or more`}</span>
          <span><i className="of-heat-unknown" />Unknown</span>
          <span><i className="of-heat-quiet" />Quiet for 5 seconds or more</span>
        </div>
        <p className="ui-field-hint">
          Each column is the order book at the end of one second; the two thin lines are the best bid and ask. Striped areas are beyond what the feed sends: unknown, not empty.
          A price row is shown only where the feed covers all of it. When a quantity goes away, this data does not say why. The picture begins when the feed starts.
        </p>
      </section>
      {shown !== null && (
        <section className="flow-panel" aria-label="Largest visible rows">
          <header className="flow-panel-head"><h3>Largest visible rows now</h3><span className="ui-field-hint">{istClock(new Date(shown.at).toISOString(), true)} IST</span></header>
          <DataTable label="List of the largest rows" dense rows={shown.rows} rowKey={(r) => String(r.from)} emptyMessage="Nothing rests in the known range." columns={[
            { key: "side", label: "Side", render: (r) => <span className={r.side === "bid" ? "up" : r.side === "ask" ? "down" : ""}>{SIDE[r.side]}</span> },
            { key: "price", label: "Price", numeric: true, render: (r) => rowText(r.from, r.to) },
            { key: "qty", label: "Quantity", numeric: true, render: (r) => qty(r.qty) },
            { key: "lots", label: "Lots", numeric: true, render: (r) => lots(r.qty) },
            { key: "away", label: "Distance", numeric: true, render: (r) => `${r.distance > 0 ? "+" : r.distance < 0 ? "−" : ""}${(Math.abs(r.distance) * tick).toFixed(digits)}` },
          ]} />
        </section>
      )}
    </>
  );
}
