import { useCallback, useEffect, useRef, useState } from "react";
import type { FeedInstrument, FlowInterval } from "../../api/orderflowFeed";
import { openFootprint, type LinkState } from "../../api/orderflowSocket";
import { zoom, type HeatView } from "../../lib/flowHeatmap";
import { readColours, type Colours } from "../../lib/flowHeatmapDraw";
import { cellAt, fittingRow, followBars, footLimits, FootStore, openingView, stacks, standsOut, type FootBar, type FootRow, type ImbalanceKind } from "../../lib/footprint";
import { drawFootprint, FOOT_AXIS, type FootKind } from "../../lib/footprintDraw";
import { formatMoney } from "../../lib/format";
import { istClock, istDay } from "../../lib/orderflow";
import { savePicture } from "../../lib/savePicture";
import { Button } from "../ui/Button";
import { DataTable } from "../ui/DataTable";
import { InlineNote } from "../ui/InlineNote";
import { SelectField } from "../ui/SelectField";
import { INTERVAL_NAMES } from "./text";
import { useChartCanvas } from "./useChartCanvas";

type Interval = Extract<FlowInterval, "1m" | "3m" | "5m" | "15m" | "30m" | "1h">;
/** Length in minutes, and the price row (in ticks) to begin with: longer bars cover more prices. */
const INTERVALS: Record<Interval, { minutes: number; row: number }> = {
  "1m": { minutes: 1, row: 10 }, "3m": { minutes: 3, row: 10 }, "5m": { minutes: 5, row: 20 }, "15m": { minutes: 15, row: 50 }, "30m": { minutes: 30, row: 50 }, "1h": { minutes: 60, row: 100 },
};
const NAMES = Object.keys(INTERVALS) as Interval[];
const ROWS = [1, 2, 5, 10, 20, 50, 100];
const BARS = 60;
const DAY_MINUTES = 1440; // the server keeps one day
const KINDS: { value: FootKind; label: string }[] = [{ value: "bidask", label: "Sold × bought" }, { value: "volume", label: "Volume" }, { value: "delta", label: "Delta" }];
const IMBALANCES: { value: ImbalanceKind; label: string }[] = [{ value: "diagonal", label: "Diagonal" }, { value: "same", label: "Same row" }, { value: "off", label: "Hidden" }];
const RATIOS = [2, 3, 4, 5];
const LEAST = ["0", "0.1", "1", "5", "10", "50"];

const markText = (marks: number, kind: ImbalanceKind) => {
  const out = standsOut(marks, kind);
  return [out.buy && (out.stackedBuy ? "Buy, stacked" : "Buy"), out.sell && (out.stackedSell ? "Sell, stacked" : "Sell")].filter(Boolean).join(" and ");
};

/** What traded at each price inside each bar (OF-502). */
export function FootprintTab({ instrument, replay }: { instrument: FeedInstrument; replay?: string }) {
  const tick = Number(instrument.tick_size);
  const step = Number(instrument.step_size);
  const base = instrument.base_asset;
  const [interval, setInterval] = useState<Interval>("1m");
  const [chosenRow, setChosenRow] = useState<number | null>(null);
  /** A larger row than the usual one, when the price had moved too far for it as the tab was opened. */
  const [fitted, setFitted] = useState<{ interval: Interval; row: number } | null>(null);
  const [kind, setKind] = useState<FootKind>("bidask");
  const [imbalance, setImbalance] = useState<ImbalanceKind>("diagonal");
  const [ratio, setRatio] = useState(3);
  const [least, setLeast] = useState("1");
  const [link, setLink] = useState<LinkState>({ connected: false, text: "" });
  const [bars, setBars] = useState<FootBar[] | null>(null);
  const [picked, setPicked] = useState<number | null>(null);
  const [reading, setReading] = useState<{ bar: FootBar; row: number; cell: FootRow | null } | null>(null);
  const [live, setLive] = useState(true);
  const { minutes, row: usualRow } = INTERVALS[interval];
  const row = chosenRow ?? (fitted?.interval === interval ? fitted.row : usualRow);
  const fits = chosenRow !== null || fitted?.interval === interval;
  const count = Math.min(BARS, DAY_MINUTES / minutes);

  const store = useRef(new FootStore(row, minutes * 60_000, count));
  const view = useRef<HeatView | null>(null);
  const keep = useRef({ time: true, price: true });
  /** The size the view was made for; null once the user has moved or zoomed it. */
  const madeFor = useRef<{ w: number; h: number } | null>(null);
  const colours = useRef<Colours | null>(null);

  const digits = instrument.tick_size.split(".")[1]?.length ?? 0;
  const priceText = useCallback((ticks: number) => (ticks * tick).toFixed(digits), [tick, digits]);
  const rowText = (n: number) => (row === 1 ? formatMoney(priceText(n)) : `${formatMoney(priceText(n * row))} to ${formatMoney(priceText((n + 1) * row - 1))}`);
  const exact = (steps: number) => (steps * step).toLocaleString("en-US", { maximumFractionDigits: 3 });
  const delta = (steps: number) => `${steps > 0 ? "+" : steps < 0 ? "−" : ""}${exact(Math.abs(steps))}`;
  const limits = () => footLimits(row, minutes * 60_000, count);

  const { box, canvas, redraw, plot, handlers } = useChartCanvas<HeatView | null>(FOOT_AXIS, {
    paint: (ctx, width, height, pointer) => {
      colours.current ??= readColours();
      const [w, h] = [width - FOOT_AXIS.right, height - FOOT_AXIS.bottom];
      const resized = madeFor.current !== null && (madeFor.current.w !== w || madeFor.current.h !== h);
      if ((view.current === null || resized) && store.current.price !== null) {
        view.current = openingView(store.current, w, h);
        madeFor.current = { w, h };
      }
      if (view.current === null) return;
      drawFootprint(ctx, { store: store.current, view: view.current, width, height, colours: colours.current, kind, imbalance, step, pointer, picked, priceText });
      if (pointer !== null) setReading(cellAt(store.current, view.current, pointer.x, pointer.y, w, h));
    },
    restyle: () => { colours.current = null; },
    view: () => view.current,
    pan: (start, dx, dy, w, h, time, price) => {
      if (start === null) return;
      madeFor.current = null;
      view.current = { ...start, right: start.right - (dx / w) * start.span * 1000, mid: start.mid + (dy / h) * start.height };
      if (time) keep.current.time = false;
      if (price) keep.current.price = false;
      setLive(keep.current.time && keep.current.price);
      redraw();
    },
    zoomBy,
    goLive,
    left: () => setReading(null),
    pick: (at, w, h) => {
      const found = view.current === null ? null : cellAt(store.current, view.current, at.x, at.y, w, h);
      if (found !== null) setPicked(found.bar.t);
    },
  });

  useEffect(() => {
    store.current = new FootStore(row, minutes * 60_000, count);
    view.current = null;
    madeFor.current = null;
    keep.current = { time: true, price: true };
    setLive(true);
    setReading(null);
    setPicked(null);
    setBars(null);
    return openFootprint(instrument.instrument_id, { interval, row, bars: count, ratio, min_qty: least }, (message) => {
      if (message.first) store.current.clear();
      store.current.add(message.bars);
      if (view.current !== null) view.current = followBars(view.current, store.current, keep.current.time, keep.current.price);
      if (message.last && message.type === "snapshot" && !fits) {
        const needed = fittingRow(store.current, ROWS, row);
        setFitted({ interval, row: needed });
        if (needed !== row) return; // it all comes again in rows of that size
      }
      if (message.last) setBars(store.current.bars);
      redraw();
    }, setLink, replay);
    // `fits` only decides what the first answer leads to: when it turns true with the same row, nothing has to be asked again.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [instrument.instrument_id, replay, interval, row, minutes, count, ratio, least, redraw]);

  useEffect(redraw, [kind, imbalance, picked, redraw]);

  function zoomBy(time: number, price: number, ax = 1, ay = 0.5) {
    if (view.current === null) return;
    // While live, the newest bar stays at the right edge.
    const next = zoom(view.current, time, price, keep.current.time ? 1 : ax, keep.current.price ? 0.5 : ay, limits());
    madeFor.current = null;
    view.current = followBars(next, store.current, keep.current.time, keep.current.price);
    redraw();
  }

  function goLive() {
    keep.current = { time: true, price: true };
    const { w, h } = plot();
    if (view.current !== null) view.current = followBars({ ...view.current, mid: openingView(store.current, w, h).mid }, store.current, true, true);
    setLive(true);
    redraw();
  }

  function pause() {
    keep.current = { time: false, price: false };
    setLive(false);
  }

  function save() {
    if (canvas.current === null || bars === null || bars.length === 0) return;
    const stamp = new Date().toISOString();
    savePicture(canvas.current, `${replay ? "Replay: " : ""}${instrument.simulated ? "SIMULATED " : ""}${instrument.symbol} on ${instrument.venue}, footprint, ${INTERVAL_NAMES[interval]} bars, rows of ${priceText(row)}, ${istDay(stamp)} ${istClock(stamp, true)} IST`,
      `footprint-${instrument.symbol}-${stamp.slice(0, 19).replace(/:/g, "")}Z.png`, colours.current ?? readColours());
  }

  const newest = bars?.[bars.length - 1] ?? null;
  const listed = bars?.find((bar) => bar.t === picked) ?? newest;
  const start = (bar: FootBar) => `${newest !== null && istDay(new Date(bar.t).toISOString()) !== istDay(new Date(newest.t).toISOString()) ? `${istDay(new Date(bar.t).toISOString())} ` : ""}${istClock(new Date(bar.t).toISOString())}`;
  const tone = (value: number) => (value > 0 ? "up" : value < 0 ? "down" : "");
  return (
    <>
      <section className="flow-panel" aria-label="Footprint">
        <header className="flow-panel-head of-controls">
          <h3>Traded at each price</h3>
          <SelectField label="Bar" value={interval} onValueChange={(v) => { setInterval(v as Interval); setChosenRow(null); }} options={NAMES.map((n) => ({ value: n, label: INTERVAL_NAMES[n] }))} />
          <SelectField label="Price row" value={String(row)} onValueChange={(v) => setChosenRow(Number(v))} options={ROWS.map((r) => ({ value: String(r), label: priceText(r) }))} />
          <SelectField label="Show" value={kind} onValueChange={(v) => setKind(v as FootKind)} options={KINDS} />
          <SelectField label="Imbalance" value={imbalance} onValueChange={(v) => setImbalance(v as ImbalanceKind)} options={IMBALANCES} />
          <SelectField label="At least" value={String(ratio)} disabled={imbalance === "off"} onValueChange={(v) => setRatio(Number(v))} options={RATIOS.map((r) => ({ value: String(r), label: `${r} times` }))} />
          <SelectField label={`From (${base})`} value={least} disabled={imbalance === "off"} onValueChange={setLeast} options={LEAST.map((q) => ({ value: q, label: q === "0" ? "Any size" : q }))} />
        </header>
        {link.text !== "" && <InlineNote tone="warn" text={link.text} />}
        <div className="of-heat-bar">
          <p className="of-readout ui-number" aria-live="off">
            {reading === null ? <span>{bars === null ? "Loading the bars…" : newest === null ? "No trade has arrived yet." : "Point at a cell to read it. Press a bar to list its rows."}</span> : (
              <>
                <span>{start(reading.bar)} IST</span>
                <span>{rowText(reading.row)}</span>
                {reading.cell === null ? <span>No trade</span> : (
                  <>
                    <span>Sold {exact(reading.cell[2])}</span>
                    <span>Bought {exact(reading.cell[1])}</span>
                    <span>Delta <b className={tone(reading.cell[1] - reading.cell[2])}>{delta(reading.cell[1] - reading.cell[2])}</b></span>
                    {markText(reading.cell[3], imbalance) !== "" && <span>Imbalance: {markText(reading.cell[3], imbalance)}</span>}
                    {reading.row === reading.bar.poc && <span>Most traded row</span>}
                  </>
                )}
              </>
            )}
          </p>
          <div className="of-heat-buttons">
            <Button aria-label="Show fewer bars" onClick={() => zoomBy(0.7, 1)}>Time +</Button>
            <Button aria-label="Show more bars" onClick={() => zoomBy(1.4, 1)}>Time −</Button>
            <Button aria-label="Show fewer prices" onClick={() => zoomBy(1, 0.7)}>Price +</Button>
            <Button aria-label="Show more prices" onClick={() => zoomBy(1, 1.4)}>Price −</Button>
            {live ? <Button onClick={pause}>{replay ? "Hold picture" : "Pause"}</Button> : <Button variant="primary" onClick={goLive}>{replay ? "Back to the replay" : "Back to live"}</Button>}
            <Button disabled={newest === null} onClick={save}>Save picture</Button>
          </div>
        </div>
        <div className="of-heat" ref={box}>
          <canvas ref={canvas} tabIndex={0} role="img"
            aria-label={`Footprint of ${instrument.symbol}, ${INTERVAL_NAMES[interval]} bars${bars === null ? "" : `, ${bars.length} loaded`}. Arrow keys move it, plus and minus zoom.`} {...handlers} />
        </div>
        <div className="of-heat-key">
          <span><i className="of-foot-key is-poc" />Most traded row (POC)</span>
          {kind === "bidask" && imbalance !== "off" && <span><i className="of-foot-key is-up" />Buying stands out</span>}
          {kind === "bidask" && imbalance !== "off" && <span><i className="of-foot-key is-down" />Selling stands out</span>}
          <span><i className="of-foot-key is-partial" />Partial bar</span>
        </div>
        <p className="ui-field-hint">
          {kind === "bidask" ? "Left: sold by aggressive sellers. Right: bought by aggressive buyers. " : ""}
          {kind === "bidask" && imbalance === "diagonal" ? `A side stands out when it is at least ${ratio} times the other side one price row away: buying against the row below, selling against the row above. Three or more in a row are drawn stronger (stacked). ` : ""}
          {kind === "bidask" && imbalance === "same" ? `A side stands out when it is at least ${ratio} times the other side in the same row. ` : ""}
          Quantities in {base}. This shows what was traded, not who traded it.
        </p>
      </section>

      {bars !== null && newest !== null && listed !== null && (
        <div className="flow-split">
          <section className="flow-panel" aria-label="Bars">
            <header className="flow-panel-head"><h3>Bars</h3></header>
            <div className="of-scroll">
              <DataTable label="Footprint of each bar" dense rows={[...bars].reverse()} rowKey={(bar) => String(bar.t)} columns={[
                { key: "time", label: "Start (IST)", render: (bar) => <button type="button" className="link-button" aria-pressed={bar.t === listed.t} onClick={() => setPicked(bar.t)}>{`${start(bar)}${bar.forming ? " now" : ""}${bar.complete ? "" : " partial"}`}</button> },
                { key: "volume", label: "Volume", numeric: true, render: (bar) => exact(bar.buy + bar.sell) },
                { key: "delta", label: "Delta", numeric: true, render: (bar) => <span className={tone(bar.buy - bar.sell)}>{delta(bar.buy - bar.sell)}</span> },
                { key: "poc", label: "POC", numeric: true, render: (bar) => (bar.poc === null ? "–" : rowText(bar.poc)) },
                { key: "stacks", label: "Stacked", render: (bar) => { const found = stacks(bar); return found.length === 0 ? "–" : found.map((s) => <span key={`${s.side}${s.from}`} className={`of-stack ${s.side === "buy" ? "up" : "down"}`}>{s.side === "buy" ? "Buy" : "Sell"} {formatMoney(priceText(s.from * row))} to {formatMoney(priceText((s.to + 1) * row - 1))}</span>); } },
              ]} />
            </div>
          </section>
          <section className="flow-panel" aria-label="Rows of one bar">
            <header className="flow-panel-head">
              <h3>Rows of {start(listed)} IST</h3>
              {picked !== null && listed.t !== newest.t && <Button onClick={() => setPicked(null)}>Follow the newest bar</Button>}
            </header>
            <div className="of-scroll">
              <DataTable label="Rows of the chosen bar" dense rows={[...listed.rows].reverse()} rowKey={(r) => String(r[0])} emptyMessage="Nothing traded in this bar." columns={[
                { key: "price", label: "Price", numeric: true, render: (r) => rowText(r[0]) },
                { key: "sold", label: "Sold", numeric: true, render: (r) => exact(r[2]) },
                { key: "bought", label: "Bought", numeric: true, render: (r) => exact(r[1]) },
                { key: "delta", label: "Delta", numeric: true, render: (r) => <span className={tone(r[1] - r[2])}>{delta(r[1] - r[2])}</span> },
                { key: "marks", label: "Stands out", render: (r) => [markText(r[3], imbalance), r[0] === listed.poc ? "POC" : ""].filter(Boolean).join(", ") || "–" },
              ]} />
            </div>
            <p className="ui-field-hint">{exact(listed.buy)} bought and {exact(listed.sell)} sold in {listed.trades.toLocaleString("en-US")} trades. The rows add up to the bar.</p>
          </section>
        </div>
      )}
    </>
  );
}
