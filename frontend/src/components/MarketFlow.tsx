import { useCallback, useEffect, useMemo, useState, type CSSProperties } from "react";
import { errorMessage } from "../api/client";
import {
  getDepth, getInstrument, getOrderFlow, getTickRecordings, startTickRecording, stopTickRecording,
  type FlowBar, type FlowLevel, type MarketDepth, type OrderFlow, type TickRecordings,
} from "../api/market";
import type { Instrument } from "../api/types";
import { formatMoney } from "../lib/format";
import { bidShare, deltaPlot, depthRows, istClock, istDay, qtyText, signedQty } from "../lib/orderflow";
import { InstrumentPicker } from "./InstrumentPicker";
import { Badge } from "./ui/Badge";
import { Banner } from "./ui/Banner";
import { Button } from "./ui/Button";
import { EmptyState } from "./ui/EmptyState";
import { SelectField } from "./ui/SelectField";

interface Props {
  /** Only the owner may start or stop a recording. */
  role: string | null;
}

export const FLOW_INSTRUMENT_KEY = "ragent.flow.instrument";
const DEPTH_MS = 1500;
const FLOW_MS = 5000;
const BUCKETS = [1, 3, 5, 15, 30, 60];
const CHART = { width: 600, height: 150 };
const STATE_TEXT: Record<MarketDepth["state"], string> = { live: "Live", stale: "Not updating", empty: "No book" };
const SIDE_TEXT = { B: "Buy", S: "Sell", N: "–" } as const;

const share = (value: number): CSSProperties => ({ "--share": value.toFixed(3) }) as CSSProperties;
const toneOf = (value: number) => (value > 0 ? "up" : value < 0 ? "down" : "");

function dayText(iso: string): string {
  const date = new Date(`${iso}T00:00:00Z`);
  return Number.isNaN(date.getTime()) ? iso : date.toLocaleDateString("en-GB", { weekday: "short", day: "2-digit", month: "short", timeZone: "UTC" });
}

/** Runs `tick` now and then every `ms` while the page is visible; aborts the request in flight on change. */
function usePolling(tick: (signal: AbortSignal) => void, ms: number, enabled: boolean) {
  useEffect(() => {
    if (!enabled) return;
    const controller = new AbortController();
    tick(controller.signal);
    const timer = window.setInterval(() => { if (document.visibilityState === "visible") tick(controller.signal); }, ms);
    return () => { controller.abort(); window.clearInterval(timer); };
  }, [tick, ms, enabled]);
}

/**
 * Markets > Depth and flow (C-4, C-5; D133, D134). The order book comes from the broker's feed. Order flow is
 * built from the trades the tick recorder stored while the feed ran; buy and sell volume are estimates.
 */
export function MarketFlow({ role }: Props) {
  const [instrument, setInstrument] = useState<Instrument | null>(null);
  const [depth, setDepth] = useState<MarketDepth | null>(null);
  const [depthError, setDepthError] = useState("");
  const [flow, setFlow] = useState<OrderFlow | null>(null);
  const [flowError, setFlowError] = useState("");
  const [bucket, setBucket] = useState(5);
  const [day, setDay] = useState<string | null>(null);
  const [picked, setPicked] = useState<string | null>(null);
  const [recordings, setRecordings] = useState<TickRecordings | null>(null);
  const [recordError, setRecordError] = useState("");
  const [busy, setBusy] = useState(false);
  const owner = role === "owner";
  const traded = instrument !== null && instrument.segment !== "IDX";
  const id = traded ? instrument.id : null;

  useEffect(() => {
    const saved = window.localStorage.getItem(FLOW_INSTRUMENT_KEY);
    if (saved) getInstrument(saved).then(setInstrument).catch(() => window.localStorage.removeItem(FLOW_INSTRUMENT_KEY));
    getTickRecordings().then(setRecordings).catch((err: unknown) => setRecordError(`Could not load the recordings: ${errorMessage(err)}`));
  }, []);

  const choose = (next: Instrument) => {
    window.localStorage.setItem(FLOW_INSTRUMENT_KEY, next.id);
    setInstrument(next);
    setDepth(null);
    setFlow(null);
    setDay(null);
    setPicked(null);
    setDepthError("");
    setFlowError("");
  };

  const loadDepth = useCallback((signal: AbortSignal) => {
    if (id === null) return;
    getDepth(id, signal)
      .then((next) => { setDepth(next); setDepthError(""); })
      .catch((err: unknown) => { if (!signal.aborted) setDepthError(`Could not load the order book: ${errorMessage(err)}`); });
  }, [id]);
  usePolling(loadDepth, DEPTH_MS, id !== null);

  const loadFlow = useCallback((signal: AbortSignal) => {
    if (id === null) return;
    getOrderFlow(id, bucket, day, signal)
      .then((next) => { setFlow(next); setFlowError(""); })
      .catch((err: unknown) => { if (!signal.aborted) setFlowError(`Could not load the order flow: ${errorMessage(err)}`); });
  }, [id, bucket, day]);
  usePolling(loadFlow, FLOW_MS, id !== null);

  const recorded = id !== null && (recordings?.recordings.some((r) => r.instrument_id === id) ?? false);
  const toggleRecording = async (instrumentId: string, on: boolean) => {
    setBusy(true);
    setRecordError("");
    try {
      setRecordings(on ? await startTickRecording(instrumentId) : await stopTickRecording(instrumentId));
    } catch (err: unknown) {
      setRecordError(`${on ? "Could not start the recording" : "Could not stop the recording"}: ${errorMessage(err)}`);
    } finally {
      setBusy(false);
    }
  };
  const openRecorded = (instrumentId: string) => {
    getInstrument(instrumentId).then(choose).catch((err: unknown) => setRecordError(`Could not open it: ${errorMessage(err)}`));
  };

  const bars = useMemo(() => flow?.bars ?? [], [flow]);
  const current = bars.find((bar) => bar.time === picked) ?? bars[bars.length - 1] ?? null;
  const paused = recordings === null ? "" : !recordings.feed_on ? recordings.feed_reason : !recordings.market_open ? "The market is closed; recording resumes at 09:15 IST on the next trading day." : "";

  return (
    <section className="flow" aria-label="Depth and order flow">
      <header className="flow-head">
        <h2>Depth and order flow</h2>
        <InstrumentPicker selected={instrument} onSelect={choose} placeholder="Choose an instrument" />
      </header>
      {instrument === null && <EmptyState message="Choose a future, an option or a stock to see its order book and its recorded trades." />}
      {instrument !== null && !traded && <EmptyState message="An index is not traded, so it has no order book and no trades. Choose its future, an option or a stock." />}
      {id !== null && (
        <div className="flow-grid">
          <section className="flow-panel" aria-label="Market depth">
            <header className="flow-panel-head">
              <h3>Market depth</h3>
              {depth !== null && <Badge variant={depth.state === "live" ? "real" : "status"}>{STATE_TEXT[depth.state]}</Badge>}
              {depth?.ltp != null && <span className="flow-ltp ui-number">{formatMoney(depth.ltp)}</span>}
            </header>
            {depthError !== "" && <Banner tone="danger" text={depthError} />}
            {depth === null && depthError === "" && <p className="ui-field-hint" role="status">Loading the order book…</p>}
            {depth !== null && depth.state === "empty" && <EmptyState message={depth.reason} />}
            {depth !== null && depth.state !== "empty" && <DepthLadder depth={depth} />}
          </section>

          <section className="flow-panel" aria-label="Order flow">
            <header className="flow-panel-head">
              <h3>Order flow</h3>
              <SelectField label="Bar" value={String(bucket)} onValueChange={(v) => { setBucket(Number(v)); setPicked(null); }}
                options={BUCKETS.map((m) => ({ value: String(m), label: m === 60 ? "1 hour" : `${m} minute${m === 1 ? "" : "s"}` }))} />
              {flow !== null && flow.dates.length > 0 && flow.date !== null && (
                <SelectField label="Day" value={flow.date} onValueChange={(v) => { setDay(v); setPicked(null); }}
                  options={flow.dates.map((d) => ({ value: d, label: dayText(d) }))} />
              )}
            </header>
            <div className="flow-record">
              <p className="ui-field-hint" role="status">
                {recorded ? `Recording this instrument's trades.${paused === "" ? "" : ` Paused: ${paused}`}`
                  : owner ? "Not recorded. Order flow needs recorded trades: start the recording before the market opens."
                  : "Not recorded. The owner starts a recording on this screen."}
              </p>
              {owner && <Button variant={recorded ? "secondary" : "primary"} busy={busy} busyLabel="Saving" onClick={() => void toggleRecording(id, !recorded)}>{recorded ? "Stop recording" : "Record trades"}</Button>}
            </div>
            {recordError !== "" && <Banner tone="danger" text={recordError} />}
            {flowError !== "" && <Banner tone="danger" text={flowError} />}
            {flow !== null && flow.summary === null && (
              <EmptyState message={recorded
                ? "No trades are stored yet. They are stored while the live feed runs in market hours (09:15 to 15:30 IST)."
                : "No trades are stored for this instrument."} />
            )}
            {flow !== null && flow.summary !== null && current !== null && (
              <>
                <dl className="flow-summary">
                  <div><dt>Buy volume</dt><dd className="ui-number up">{qtyText(flow.summary.buy)}</dd></div>
                  <div><dt>Sell volume</dt><dd className="ui-number down">{qtyText(flow.summary.sell)}</dd></div>
                  <div><dt>Delta</dt><dd className={`ui-number ${toneOf(flow.summary.delta)}`}>{signedQty(flow.summary.delta)}</dd></div>
                  <div><dt>Volume</dt><dd className="ui-number">{qtyText(flow.summary.volume)}</dd></div>
                  <div><dt>Recorded</dt><dd className="ui-number">{istClock(flow.summary.first)} to {istClock(flow.summary.last)}</dd></div>
                </dl>
                <DeltaChart bars={bars} current={current} onPick={setPicked} />
                <BarsTable bars={bars} current={current} onPick={setPicked} />
                <div className="flow-split">
                  <Levels title={`Footprint of the ${istClock(current.time)} bar`} levels={current.levels} poc={current.poc} />
                  <Levels title="Day profile" levels={flow.profile} poc={null} />
                </div>
                <Tape flow={flow} />
                <p className="ui-field-hint flow-note">
                  Buy and sell are estimates. The feed sends updates, not every trade: each rise in the day's volume is one print at the last price.
                  It counts as a buy at or above the ask that stood before it, as a sell at or below the bid, and otherwise follows the price change.
                  Price rows are {flow.row_size} wide.
                </p>
              </>
            )}
          </section>
        </div>
      )}
      <Recordings data={recordings} owner={owner} busy={busy} onOpen={openRecorded} onStop={(instrumentId) => void toggleRecording(instrumentId, false)} />
    </section>
  );
}

function DepthLadder({ depth }: { depth: MarketDepth }) {
  const rows = depthRows(depth);
  const balance = bidShare(depth.total_bid_qty, depth.total_ask_qty);
  const pct = balance === null ? null : Math.round(balance * 100);
  return (
    <>
      <table className="ui-table depth-table">
        <thead>
          <tr>
            <th scope="col" className="ui-number">Orders</th><th scope="col" className="ui-number">Qty</th><th scope="col" className="ui-number">Bid</th>
            <th scope="col" className="ui-number">Ask</th><th scope="col" className="ui-number">Qty</th><th scope="col" className="ui-number">Orders</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row, i) => (
            <tr key={i}>
              <td className="ui-number">{qtyText(row.bid?.orders ?? null)}</td>
              <td className="ui-number depth-bid" style={share(row.bidShare)}>{qtyText(row.bid?.qty ?? null)}</td>
              <td className="ui-number up">{row.bid ? formatMoney(row.bid.price) : "–"}</td>
              <td className="ui-number down">{row.ask ? formatMoney(row.ask.price) : "–"}</td>
              <td className="ui-number depth-ask" style={share(row.askShare)}>{qtyText(row.ask?.qty ?? null)}</td>
              <td className="ui-number">{qtyText(row.ask?.orders ?? null)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {pct !== null && (
        <div className="depth-total">
          <span className="ui-number up">{qtyText(depth.total_bid_qty)} to buy</span>
          <div className="depth-balance" role="img" aria-label={`Buyers hold ${pct}% of the waiting quantity, sellers ${100 - pct}%`}><span style={{ width: `${pct}%` }} /></div>
          <span className="ui-number down">{qtyText(depth.total_ask_qty)} to sell</span>
        </div>
      )}
      <p className="ui-field-hint">
        {depth.state === "stale" ? depth.reason : `Five best prices on each side. Day volume ${qtyText(depth.volume)}${depth.last_qty !== null ? `, last trade ${qtyText(depth.last_qty)}` : ""}.`}
      </p>
    </>
  );
}

function DeltaChart({ bars, current, onPick }: { bars: FlowBar[]; current: FlowBar; onPick: (time: string) => void }) {
  const plot = useMemo(() => deltaPlot(bars, CHART.width, CHART.height), [bars]);
  const last = bars[bars.length - 1];
  return (
    <figure className="flow-chart">
      <svg viewBox={`0 0 ${CHART.width} ${CHART.height}`} preserveAspectRatio="none" role="img"
        aria-label={`Delta of each bar, and the running total below. ${bars.length} bars; the running total ends at ${signedQty(last.cum_delta)}.`}>
        <line x1={0} x2={CHART.width} y1={plot.zeroY} y2={plot.zeroY} className="flow-zero" />
        {plot.columns.map((column, i) => (
          <rect key={bars[i].time} x={column.x} y={column.y} width={column.width} height={column.height}
            className={`${column.up ? "flow-up" : "flow-down"}${bars[i].time === current.time ? " is-current" : ""}`} onClick={() => onPick(bars[i].time)}>
            <title>{`${istClock(bars[i].time)}  delta ${signedQty(bars[i].delta)}`}</title>
          </rect>
        ))}
        <polyline points={plot.line} className="flow-line" />
      </svg>
      <figcaption className="ui-field-hint">Top: buy minus sell volume of each bar. Line: the running total for the day.</figcaption>
    </figure>
  );
}

function BarsTable({ bars, current, onPick }: { bars: FlowBar[]; current: FlowBar; onPick: (time: string) => void }) {
  return (
    <div className="ui-table-box flow-bars">
      <table className="ui-table">
        <thead>
          <tr>
            <th scope="col">Bar</th><th scope="col" className="ui-number">Close</th><th scope="col" className="ui-number">Buy</th><th scope="col" className="ui-number">Sell</th>
            <th scope="col" className="ui-number">Delta</th><th scope="col" className="ui-number">Running</th><th scope="col" className="ui-number">Volume</th>
          </tr>
        </thead>
        <tbody>
          {[...bars].reverse().map((bar) => (
            <tr key={bar.time} className={bar.time === current.time ? "is-current" : undefined}>
              <td><button type="button" className="link-button" aria-pressed={bar.time === current.time} onClick={() => onPick(bar.time)}>{istClock(bar.time)}</button></td>
              <td className="ui-number">{formatMoney(bar.close)}</td>
              <td className="ui-number">{qtyText(bar.buy)}</td>
              <td className="ui-number">{qtyText(bar.sell)}</td>
              <td className={`ui-number ${toneOf(bar.delta)}`}>{signedQty(bar.delta)}</td>
              <td className={`ui-number ${toneOf(bar.cum_delta)}`}>{signedQty(bar.cum_delta)}</td>
              <td className="ui-number">{qtyText(bar.volume)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Levels({ title, levels, poc }: { title: string; levels: FlowLevel[]; poc: string | null }) {
  const largest = Math.max(1, ...levels.map((level) => Math.max(level.buy, level.sell)));
  return (
    <section className="flow-levels" aria-label={title}>
      <h4>{title}</h4>
      {levels.length === 0 ? <p className="ui-field-hint">No buy or sell volume in this bar.</p> : (
        <div className="ui-table-box">
          <table className="ui-table">
            <thead><tr><th scope="col" className="ui-number">Sell</th><th scope="col" className="ui-number">Price</th><th scope="col" className="ui-number">Buy</th></tr></thead>
            <tbody>
              {levels.map((level) => (
                <tr key={level.price} className={level.price === poc ? "is-poc" : undefined}>
                  <td className="ui-number flow-sell" style={share(level.sell / largest)}>{qtyText(level.sell)}</td>
                  <td className="ui-number">{formatMoney(level.price)}{level.price === poc && <span className="flow-poc" title="Most traded price of this bar"> POC</span>}</td>
                  <td className="ui-number flow-buy" style={share(level.buy / largest)}>{qtyText(level.buy)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

function Tape({ flow }: { flow: OrderFlow }) {
  return (
    <section className="flow-levels" aria-label="Latest prints">
      <h4>Latest prints</h4>
      <div className="ui-table-box flow-tape">
        <table className="ui-table">
          <thead><tr><th scope="col">Time</th><th scope="col" className="ui-number">Price</th><th scope="col" className="ui-number">Qty</th><th scope="col">Side</th></tr></thead>
          <tbody>
            {flow.tape.map((print, i) => (
              <tr key={`${print.time}-${i}`}>
                <td className="flow-time">{istClock(print.time, true)}</td>
                <td className="ui-number">{formatMoney(print.price)}</td>
                <td className="ui-number">{qtyText(print.qty)}</td>
                <td className={print.side === "B" ? "up" : print.side === "S" ? "down" : ""}>{SIDE_TEXT[print.side]}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function Recordings({ data, owner, busy, onOpen, onStop }: { data: TickRecordings | null; owner: boolean; busy: boolean; onOpen: (id: string) => void; onStop: (id: string) => void }) {
  if (data === null) return null;
  return (
    <section className="flow-panel" aria-label="Recorded instruments">
      <header className="flow-panel-head">
        <h3>Recorded instruments</h3>
        <span className="ui-field-hint">{data.recordings.length} of {data.cap}</span>
        <Badge variant={data.feed_on && data.market_open ? "real" : "status"}>{!data.feed_on ? "Feed off" : data.market_open ? "Recording" : "Market closed"}</Badge>
      </header>
      {!data.feed_on && <p className="ui-field-hint">{data.feed_reason} Trades are stored only while the feed runs.</p>}
      {data.recorder.not_streaming > 0 && (
        <p className="ui-field-error" role="alert">
          {data.recorder.not_streaming} recorded instrument{data.recorder.not_streaming === 1 ? "" : "s"} not streaming: every live quote subscription is in use. Close other screens.
        </p>
      )}
      {data.recorder.last_error !== "" && <p className="ui-field-error" role="alert">The recorder could not save or read ({data.recorder.last_error}). It tries again every few seconds.</p>}
      <p className="ui-field-hint">{data.keep_days > 0 ? `Recorded trades are kept for ${data.keep_days} days.` : "Recorded trades are kept until you delete them."}</p>
      {data.recordings.length === 0 ? <p className="ui-field-hint">Nothing is recorded yet.{owner ? " Choose an instrument above and press Record trades." : ""}</p> : (
        <div className="ui-table-box">
          <table className="ui-table">
            <thead><tr><th scope="col">Instrument</th><th scope="col" className="ui-number">Trades today</th><th scope="col">Last trade</th><th scope="col">Since</th>{owner && <th scope="col"><span className="sr-only">Actions</span></th>}</tr></thead>
            <tbody>
              {data.recordings.map((row) => (
                <tr key={row.instrument_id}>
                  <td><button type="button" className="link-button" onClick={() => onOpen(row.instrument_id)}>{row.symbol}</button>{!row.has_token && <span className="ui-field-hint"> (no broker token)</span>}</td>
                  <td className="ui-number">{row.ticks_today.toLocaleString("en-IN")}</td>
                  <td className="flow-time">{row.last_tick_at === null ? "–" : istClock(row.last_tick_at, true)}</td>
                  <td>{istDay(row.since)}</td>
                  {owner && <td><Button disabled={busy} onClick={() => onStop(row.instrument_id)} aria-label={`Stop recording ${row.symbol}`}>Stop</Button></td>}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
