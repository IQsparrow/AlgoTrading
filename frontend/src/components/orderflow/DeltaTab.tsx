import { useEffect, useMemo, useState, type PointerEvent } from "react";
import { errorMessage } from "../../api/client";
import {
  FLOW_INTERVALS, getDelta, getLargeTrades, type CvdReset, type DeltaSeries, type FeedBar, type FeedInstrument, type FlowInterval, type LargeTrade,
} from "../../api/orderflowFeed";
import { barAt, flowPlot } from "../../lib/flowPlot";
import { formatMoney } from "../../lib/format";
import { istClock, istDay } from "../../lib/orderflow";
import { Banner } from "../ui/Banner";
import { DataTable } from "../ui/DataTable";
import { EmptyState } from "../ui/EmptyState";
import { InlineNote } from "../ui/InlineNote";
import { SelectField } from "../ui/SelectField";
import { INTERVAL_NAMES, price, sideText, signed, toneOf } from "./text";

const POLL_MS = 2000;
const WIDTH = 1000;
const HEIGHT = 110;
const MINUTES: Record<FlowInterval, number> = { "1s": 1 / 60, "5s": 5 / 60, "15s": 0.25, "30s": 0.5, "1m": 1, "3m": 3, "5m": 5, "15m": 15, "30m": 30, "1h": 60 };
const RESETS: { value: CvdReset; label: string }[] = [
  { value: "session", label: "Today (from 05:30 IST)" },
  { value: "rolling", label: "Rolling" },
  { value: "start", label: "Since the feed started" },
];
const WINDOWS = [5, 15, 30, 60, 240, 1440];
/** The server's limits: from one bar up to an hour for bars under a minute, else a day. */
const windowsFor = (interval: FlowInterval) => WINDOWS.filter((w) => w >= MINUTES[interval] && w <= (MINUTES[interval] < 1 ? 60 : 1440));
const windowName = (minutes: number) => (minutes >= 60 ? `${minutes / 60} hour${minutes === 60 ? "" : "s"}` : `${minutes} minutes`);

/** Delta, CVD and large trades of the running contract (OF-301 to OF-304). */
export function DeltaTab({ instrument, replay }: { instrument: FeedInstrument; replay?: string }) {
  const [interval, setInterval] = useState<FlowInterval>("1m");
  const [reset, setReset] = useState<CvdReset>("session");
  const [windowMinutes, setWindowMinutes] = useState(60);
  const [series, setSeries] = useState<DeltaSeries | null>(null);
  const [large, setLarge] = useState<LargeTrade[] | null>(null);
  const [error, setError] = useState("");
  const id = instrument.instrument_id;

  useEffect(() => {
    const controller = new AbortController();
    const load = () => {
      Promise.all([getDelta(id, { interval, cvd: reset, windowMinutes }, controller.signal, replay), getLargeTrades(id, controller.signal, replay)]).then(([next, trades]) => {
        if (controller.signal.aborted) return;
        setSeries(next);
        setLarge(trades);
        setError("");
      }).catch((err: unknown) => {
        if (controller.signal.aborted) return;
        setSeries(null); // never leave old figures on screen as if they were current
        setLarge(null);
        setError(errorMessage(err));
      });
    };
    load();
    const timer = window.setInterval(() => { if (document.visibilityState === "visible") load(); }, POLL_MS);
    return () => { controller.abort(); window.clearInterval(timer); };
  }, [id, replay, interval, reset, windowMinutes]);

  function pickInterval(value: string) {
    const next = value as FlowInterval;
    setInterval(next);
    if (!windowsFor(next).includes(windowMinutes)) setWindowMinutes(60);
  }

  // Labels follow the answer on screen, not the choice whose answer is still on its way.
  const shown = series?.interval ?? interval;
  const last = series?.bars[series.bars.length - 1];
  const seconds = MINUTES[shown] < 1;
  return (
    <>
      <section className="flow-panel" aria-label="Delta and CVD">
        <header className="flow-panel-head of-controls">
          <h3>Price, delta and CVD</h3>
          <SelectField label="Bar" value={interval} onValueChange={pickInterval} options={FLOW_INTERVALS.map((i) => ({ value: i, label: INTERVAL_NAMES[i] }))} />
          <SelectField label="CVD counts" value={reset} onValueChange={(value) => setReset(value as CvdReset)} options={RESETS} />
          {reset === "rolling" && (
            <SelectField label="Over the last" value={String(windowMinutes)} onValueChange={(value) => setWindowMinutes(Number(value))}
              options={windowsFor(interval).map((w) => ({ value: String(w), label: windowName(w) }))} />
          )}
        </header>
        {error !== "" && <Banner tone="danger" text={`Could not read delta and CVD: ${error}`} />}
        {series === null && error === "" && <p className="ui-field-hint" role="status">Loading delta and CVD…</p>}
        {series !== null && last === undefined && <EmptyState message="No trade has arrived yet." />}
        {series !== null && last !== undefined && (
          <>
            {!last.cvd_complete && (
              <InlineNote text={series.missing_trades > 0 ? "This CVD misses trades that never arrived."
                : `This CVD is partial: the feed began at ${series.since === null ? "–" : istClock(series.since, true)} IST, after the time the CVD counts from.`} />
            )}
            <FlowCharts bars={series.bars} seconds={seconds} base={instrument.base_asset} />
          </>
        )}
      </section>

      {series !== null && last !== undefined && (
        <div className="flow-split">
          <section className="flow-panel" aria-label="Bars">
            <header className="flow-panel-head"><h3>Bars</h3></header>
            <div className="of-scroll">
              <DataTable label="Delta and CVD of each bar" dense rows={[...series.bars].reverse()} rowKey={(bar) => bar.time} columns={[
                { key: "time", label: "Start (IST)", render: (bar) => `${istClock(bar.time, seconds)}${bar.forming ? " now" : ""}${bar.complete ? "" : " partial"}` },
                { key: "buy", label: "Buy", numeric: true, render: (bar) => bar.buy },
                { key: "sell", label: "Sell", numeric: true, render: (bar) => bar.sell },
                { key: "delta", label: "Delta", numeric: true, render: (bar) => <span className={toneOf(bar.delta)}>{signed(bar.delta)}</span> },
                { key: "pct", label: "Delta %", numeric: true, render: (bar) => (bar.delta_percent === null ? "–" : signed(bar.delta_percent)) },
                { key: "cvd", label: "CVD", numeric: true, render: (bar) => <span className={toneOf(bar.cvd)}>{signed(bar.cvd)}</span> },
              ]} />
            </div>
          </section>
          <section className="flow-panel" aria-label="Large trades">
            <header className="flow-panel-head"><h3>Large trades</h3></header>
            <div className="of-scroll">
              <DataTable label="List of large trades" dense rows={large ?? []} rowKey={(trade) => String(trade.trade_id)}
                emptyMessage="No large trade yet. The first 50 trades only set the scale." columns={[
                  { key: "time", label: "Time (IST)", render: (trade) => istClock(trade.time, true) },
                  { key: "side", label: "Aggressor", render: (trade) => sideText(trade.side) },
                  { key: "price", label: "Price", numeric: true, render: (trade) => price(trade.price) },
                  { key: "qty", label: "Qty", numeric: true, render: (trade) => trade.qty },
                  { key: "value", label: "Value", numeric: true, render: (trade) => Number(trade.value).toLocaleString("en-US") },
                  { key: "over", label: "Larger than", numeric: true, render: (trade) => trade.threshold },
                ]} />
            </div>
            <p className="ui-field-hint">Quantity in {instrument.base_asset}, value in {instrument.quote_asset}. Larger than 99 in 100 of the 2,000 trades before it. This says how big a trade was, not who made it.</p>
          </section>
        </div>
      )}
    </>
  );
}

/** Three plots, one above the other, because price, delta and CVD have different scales. */
function FlowCharts({ bars, seconds, base }: { bars: FeedBar[]; seconds: boolean; base: string }) {
  const [hover, setHover] = useState<number | null>(null);
  const plot = useMemo(() => flowPlot(bars, WIDTH, HEIGHT), [bars]);
  const index = hover !== null && hover < bars.length ? hover : bars.length - 1;
  const bar = bars[index];
  const point = (event: PointerEvent<HTMLDivElement>) => {
    const box = event.currentTarget.getBoundingClientRect();
    if (box.width > 0) setHover(barAt((event.clientX - box.left) / box.width, bars.length));
  };
  const sameDay = istDay(bars[0].time) === istDay(bars[bars.length - 1].time);
  const stamp = (time: string) => `${sameDay ? "" : `${istDay(time)} `}${istClock(time, seconds)}`;
  const back = plot.partial.map((run) => <rect key={run.x} x={run.x} y={0} width={run.width} height={HEIGHT} className="of-partial" />);
  const cross = hover !== null && <line x1={(index + 0.5) * plot.step} x2={(index + 0.5) * plot.step} y1={0} y2={HEIGHT} className="of-cross" />;
  const frame = { viewBox: `0 0 ${WIDTH} ${HEIGHT}`, preserveAspectRatio: "none", role: "img" } as const;
  const digits = (value: number) => value.toLocaleString("en-US", { maximumFractionDigits: Math.abs(value) >= 100 ? 0 : 2 });
  return (
    <figure className="of-charts">
      <p className="of-readout ui-number" aria-live="off">
        <span>{stamp(bar.time)} IST{bar.forming ? ", forming" : ""}{bar.complete ? "" : ", partial"}</span>
        <span>Price {price(bar.close)}</span>
        <span>Buy {bar.buy}</span>
        <span>Sell {bar.sell}</span>
        <span>Delta <b className={toneOf(bar.delta)}>{signed(bar.delta)}</b></span>
        <span>CVD <b className={toneOf(bar.cvd)}>{signed(bar.cvd)}</b></span>
      </p>
      <div className="of-plots" onPointerMove={point} onPointerDown={point} onPointerLeave={() => setHover(null)}>
        <div className="of-plot">
          <span className="of-name">Price</span>
          <svg {...frame} aria-label={`Price, from ${formatMoney(String(plot.price.low))} to ${formatMoney(String(plot.price.high))}`}>
            {back}<polyline points={plot.price.points} className="flow-line" />{cross}
          </svg>
          <span className="of-high ui-number">{formatMoney(String(plot.price.high))}</span><span className="of-low ui-number">{formatMoney(String(plot.price.low))}</span>
        </div>
        <div className="of-plot">
          <span className="of-name">Delta ({base})</span>
          <svg {...frame} aria-label={`Delta of each bar, up to ${digits(plot.delta.peak)} ${base}. ${bars.length} bars.`}>
            {back}
            {plot.delta.columns.map((c) => <rect key={c.index} x={c.x} y={c.y} width={c.width} height={c.height} className={c.up ? "flow-up" : "flow-down"} />)}
            <line x1={0} x2={WIDTH} y1={plot.delta.zeroY} y2={plot.delta.zeroY} className="flow-zero" />{cross}
          </svg>
          <span className="of-high ui-number">+{digits(plot.delta.peak)}</span><span className="of-low ui-number">−{digits(plot.delta.peak)}</span>
        </div>
        <div className="of-plot">
          <span className="of-name">CVD ({base})</span>
          <svg {...frame} aria-label={`CVD, ending at ${signed(bars[bars.length - 1].cvd)} ${base}`}>
            {back}
            {plot.cvd.zeroY !== null && <line x1={0} x2={WIDTH} y1={plot.cvd.zeroY} y2={plot.cvd.zeroY} className="flow-zero" />}
            <polyline points={plot.cvd.points} className="flow-line" />{cross}
          </svg>
          <span className="of-high ui-number">{digits(plot.cvd.high)}</span><span className="of-low ui-number">{digits(plot.cvd.low).replace("-", "−")}</span>
        </div>
      </div>
      <figcaption className="ui-field-hint">
        From {stamp(bars[0].time)} to {stamp(bars[bars.length - 1].time)} IST. Bars above the line: more was bought by aggressive buyers than sold by aggressive sellers.
        {plot.partial.length > 0 && " Shaded: trades are missing or the feed did not cover the whole bar."}
      </figcaption>
    </figure>
  );
}
