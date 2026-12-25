import type { OrderFlowFeed } from "../../api/orderflowFeed";
import { istClock } from "../../lib/orderflow";
import { DataTable } from "../ui/DataTable";
import { KpiCard } from "../ui/KpiCard";
import { FaultTable } from "./faults";
import { ms, price, sideText, signed, toneOf } from "./text";

/** The live book, the last minutes and the health of the feed. */
export function Overview({ feed }: { feed: OrderFlowFeed }) {
  const { instrument, book, flow, health } = feed;
  const latest = flow?.bars[flow.bars.length - 1];
  const rows = book === null ? [] : Array.from({ length: Math.max(book.bids.length, book.asks.length) }, (_, i) => ({ i, bid: book.bids[i], ask: book.asks[i] }));
  return (
    <>
      <div className="ui-kpi-grid">
        <KpiCard label="Best bid" value={price(book?.best_bid)} context={book === null ? "no valid book" : `highest price to buy, ${book.bids[0]?.qty ?? "–"} waiting`} />
        <KpiCard label="Best ask" value={price(book?.best_ask)} context={book === null ? "no valid book" : `lowest price to sell, ${book.asks[0]?.qty ?? "–"} waiting`} />
        <KpiCard label="Spread" value={price(book?.spread)} context={book?.mid == null ? "no valid book" : `mid ${book.mid}`} />
        <KpiCard label="CVD" value={flow === null ? "–" : <span className={toneOf(flow.cvd)}>{signed(flow.cvd)}</span>}
          context={flow?.since ? `since ${istClock(flow.since, true)} IST` : "no trades yet"} />
      </div>

      <div className="flow-grid">
        <section className="flow-panel" aria-label="Order book">
          <header className="flow-panel-head"><h3>Order book</h3></header>
          <DataTable label="Ten best levels" dense rows={rows} rowKey={(row) => String(row.i)} emptyMessage="No valid book right now." columns={[
            { key: "bq", label: "Bid qty", numeric: true, render: (row) => row.bid?.qty ?? "–" },
            { key: "bid", label: "Bid", numeric: true, render: (row) => <span className="up">{price(row.bid?.price)}</span> },
            { key: "ask", label: "Ask", numeric: true, render: (row) => <span className="down">{price(row.ask?.price)}</span> },
            { key: "aq", label: "Ask qty", numeric: true, render: (row) => row.ask?.qty ?? "–" },
          ]} />
          <p className="ui-field-hint">Quantities are in {instrument?.base_asset ?? "the base asset"}. {book?.known_from && book.known_to
            ? `Known from ${price(book.known_from)} to ${price(book.known_to)}; prices outside are unknown, not empty.` : ""}</p>
        </section>

        <section className="flow-panel" aria-label="Delta">
          <header className="flow-panel-head">
            <h3>Delta by minute</h3>
            {latest && <span className={`flow-ltp ui-number ${toneOf(latest.delta)}`}>{signed(latest.delta)}</span>}
          </header>
          <DataTable label="Delta by minute" dense rows={(flow?.bars ?? []).slice(-10).reverse()} rowKey={(bar) => bar.time} emptyMessage="No trades yet." columns={[
            { key: "time", label: "Minute (IST)", render: (bar) => istClock(bar.time) },
            { key: "buy", label: "Buy", numeric: true, render: (bar) => bar.buy },
            { key: "sell", label: "Sell", numeric: true, render: (bar) => bar.sell },
            { key: "delta", label: "Delta", numeric: true, render: (bar) => <span className={toneOf(bar.delta)}>{signed(bar.delta)}</span> },
            { key: "pct", label: "Delta %", numeric: true, render: (bar) => (bar.delta_percent === null ? "–" : signed(bar.delta_percent)) },
            { key: "cvd", label: "CVD", numeric: true, render: (bar) => <span className={toneOf(bar.cvd)}>{signed(bar.cvd)}</span> },
          ]} />
          <h3>Latest trades</h3>
          <DataTable label="Latest trades" dense rows={(flow?.recent ?? []).slice(0, 8)} rowKey={(trade) => String(trade.trade_id)} emptyMessage="No trades yet." columns={[
            { key: "time", label: "Time (IST)", render: (trade) => istClock(trade.time, true) },
            { key: "side", label: "Aggressor", render: (trade) => sideText(trade.side) },
            { key: "price", label: "Price", numeric: true, render: (trade) => price(trade.price) },
            { key: "qty", label: "Qty", numeric: true, render: (trade) => trade.qty },
          ]} />
          <p className="ui-field-hint">Each row is one aggregate trade: several fills at one price from one order, not one exchange fill.</p>
        </section>
      </div>

      {health !== null && (
        <section className="flow-panel" aria-label="Feed health">
          <header className="flow-panel-head"><h3>Feed health</h3></header>
          <dl className="flow-summary is-three">
            <div><dt>Last event</dt><dd className="ui-number">{health.last_event_age_ms === null ? "–" : `${ms(health.last_event_age_ms)} ago`}</dd></div>
            <div><dt>Delay, typical / worst 5%</dt><dd className="ui-number">{ms(health.latency_ms_p50)} / {ms(health.latency_ms_p95)}</dd></div>
            <div><dt>Book updates</dt><dd className="ui-number">{health.updates_applied.toLocaleString("en-IN")}</dd></div>
            <div><dt>Gaps / reconnects</dt><dd className="ui-number">{health.sequence_gaps} / {health.reconnects}</dd></div>
            <div><dt>Checked against the exchange</dt><dd className="ui-number">{health.book_checks === 0 ? "Not yet" : `${health.book_checks} times, ${health.book_mismatches} corrected`}</dd></div>
            <div><dt>Recording</dt><dd>{health.recording ? "On" : "Off, nothing is stored"}</dd></div>
          </dl>
          <FaultTable label="Faults of the feed" faults={feed.quality} empty="No fault since the start." />
          <p className="ui-field-hint">The feed starts again by itself after a server restart, until the owner presses Stop. This list starts empty each time; Data health keeps those of a recording.</p>
        </section>
      )}
    </>
  );
}
