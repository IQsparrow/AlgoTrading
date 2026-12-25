import { memo, useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties } from "react";
import { openIndiaDom, type IndiaContract, type IndiaDomMessage, type IndiaLadderRow } from "../../api/indiaOrderflow";
import type { LinkState } from "../../api/orderflowSocket";
import { formatMoney } from "../../lib/format";
import { QUALITY } from "../../lib/indiaOrderflow";
import { istClock } from "../../lib/orderflow";
import { Button } from "../ui/Button";
import { InlineNote } from "../ui/InlineNote";
import { SelectField } from "../ui/SelectField";
import { StatusPill } from "../ui/StatusPill";

const ROWS = [1, 2, 5, 10, 20, 50, 100];
const HALVES = [10, 15, 25, 50, 100];
const SIZES = [{ value: "small", label: "Small" }, { value: "normal", label: "Normal" }, { value: "large", label: "Large" }];
const UNITS = [{ value: "qty", label: "Quantity" }, { value: "lots", label: "Lots" }];
const BID_AT_LEAST = 1;
const ASK_AT_LEAST = 2;
const share = (value: number): CSSProperties => ({ "--share": value.toFixed(3) }) as CSSProperties;
const time = (ms: number | null | undefined) => (ms == null ? "–" : istClock(new Date(ms).toISOString(), true));

/** The live price ladder of one Indian contract (IOF-012): the bids and asks the feed shows, and the figures of the book. Read only: nothing here can
 * place an order. A price beyond the last level of the feed shows "?", never an empty cell. */
export function IndiaDomTab({ contract }: { contract: IndiaContract }) {
  const [row, setRow] = useState(1);
  const [half, setHalf] = useState(contract.depth_levels > 10 ? 25 : 10);
  const [size, setSize] = useState("normal");
  const [unit, setUnit] = useState("qty");
  const [link, setLink] = useState<LinkState>({ connected: false, text: "" });
  const [live, setLive] = useState<IndiaDomMessage | null>(null);
  const [held, setHeld] = useState<IndiaDomMessage | null>(null);
  const [follow, setFollow] = useState(true);
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    setLive(null);
    setHeld(null);
    return openIndiaDom(contract.id, { row, half }, setLive, (state) => {
      setLink(state);
      if (!state.connected) setLive(null); // never leave old quantities on screen as if they were current
    });
  }, [contract.id, row, half]);

  const shown = held ?? live;
  const data = shown?.data;
  const rows = data?.rows ?? null;
  const [bestBid, bestAsk] = shown?.best ?? [null, null];
  const at = (price: number | null | undefined) => (price == null ? null : Math.floor(price / row));
  const [bidRow, askRow, lastRow] = [at(bestBid), at(bestAsk), at(data?.last)];

  // Keep the best prices in view; the page itself never moves. Scrolling by hand switches this off.
  useLayoutEffect(() => {
    const view = box.current;
    const best = view?.querySelector<HTMLElement>("tr.is-best");
    if (!follow || !view || !best) return;
    const place = best.offsetTop - view.scrollTop;
    if (place < view.clientHeight * 0.25 || place > view.clientHeight * 0.75) view.scrollTop = best.offsetTop - view.clientHeight / 2;
  }, [follow, rows, size]);

  const tick = Number(contract.tick_size);
  const digits = contract.tick_size.split(".")[1]?.replace(/0+$/, "").length ?? 0;
  const priceText = (ticks: number | null | undefined) => (ticks == null ? "–" : formatMoney((ticks * tick).toFixed(digits), digits));
  const lots = unit === "lots";
  const qty = (value: number | null | undefined) => (value == null ? "–" : (lots ? value / contract.lot_size : value).toLocaleString("en-IN", { maximumFractionDigits: 1 }));
  const top = useMemo(() => Math.max(1, ...(rows ?? []).flatMap((r) => [r[1] ?? 0, r[2] ?? 0])), [rows]);
  const quality = shown === null ? null : shown.status === "STOPPED" ? { text: "Stopped", tone: "grey" as const } : QUALITY[shown.status];
  const figures = data?.figures ?? null;

  return (
    <div className="of-dom">
      <section className="flow-panel" aria-label="Price ladder">
        <header className="flow-panel-head of-controls">
          <h3>Price ladder</h3>
          <SelectField label="Price row" value={String(row)} onValueChange={(v) => setRow(Number(v))} options={ROWS.map((r) => ({ value: String(r), label: (r * tick).toFixed(digits) }))} />
          <SelectField label="Rows each side" value={String(half)} onValueChange={(v) => setHalf(Number(v))} options={HALVES.map((n) => ({ value: String(n) }))} />
          <SelectField label="Show" value={unit} onValueChange={setUnit} options={UNITS} />
          <SelectField label="Text size" value={size} onValueChange={setSize} options={SIZES} />
        </header>
        <div className="flow-panel-head">
          {quality !== null && <StatusPill tone={quality.tone}>{quality.text}</StatusPill>}
          <span className="ui-field-hint of-push">{`Book of ${time(data?.book_ms)} IST`}</span>
          <Button disabled={rows === null || follow} onClick={() => setFollow(true)}>Back to the price</Button>
          {held === null
            ? <Button disabled={rows === null} onClick={() => setHeld(live)}>Pause</Button>
            : <Button variant="primary" onClick={() => setHeld(null)}>Back to live</Button>}
        </div>
        {held !== null && <InlineNote tone="warn" text={`Paused at ${time(held.data.book_ms)} IST. The market moves on.`} />}
        {link.text !== "" && <InlineNote tone="warn" text={link.text} />}
        {shown === null && link.text === "" && <p className="ui-field-hint" role="status">Loading the ladder…</p>}
        {held === null && shown?.status === "STALE" && <InlineNote tone="warn" text={`These quantities may be old: ${shown.reason}.`} />}
        {held === null && shown?.status === "PARTIAL" && <InlineNote tone="warn" text={`The book is not whole: ${shown.reason}.`} />}
        {shown !== null && rows === null && <InlineNote tone="warn" text={`No quantities are shown${shown.reason === "" ? "" : `: ${shown.reason.replace(/\.$/, "")}`}.`} />}
        {rows !== null && (
          <div ref={box} className="ui-table-box ui-table-dense of-ladder-box" role="region" aria-label="Ladder" tabIndex={0}
            onWheel={() => setFollow(false)} onTouchMove={() => setFollow(false)} onKeyDown={(event) => { if (/^(Arrow|Page|Home|End)/.test(event.key)) setFollow(false); }}>
            <table className={`ui-table of-ladder is-${size}`}>
              <caption className="sr-only">Resting quantity at each price, highest price first. Total adds up from the best price outward.</caption>
              <thead><tr><th scope="col" className="ui-number">Total</th><th scope="col" className="ui-number">Bids</th><th scope="col" className="ui-number">Price</th><th scope="col" className="ui-number">Asks</th><th scope="col" className="ui-number">Total</th></tr></thead>
              <tbody>
                {rows.map(([n, bid, ask, bidTotal, askTotal, marks]) => (
                  <Row key={n} price={priceText(n * row)} bid={bid} ask={ask} bidTotal={bidTotal} askTotal={askTotal} marks={marks} top={top} per={lots ? contract.lot_size : 1}
                    isBid={n === bidRow} isAsk={n === askRow} isLast={n === lastRow} />
                ))}
              </tbody>
            </table>
          </div>
        )}
        <p className="ui-field-hint">
          {`Resting orders in ${lots ? `lots of ${contract.lot_size}` : "units"}. ${data?.levels === undefined ? "" : `The feed shows the best ${data.levels} prices on each side, not the whole market. `}`}
          A question mark is a price beyond that: unknown, not empty. The yellow edge marks the last traded price.
          {row > 1 && " A row begins at the price shown; a plus sign means at least that much."}
        </p>
      </section>

      <section className="flow-panel" aria-label="Book figures">
        <header className="flow-panel-head"><h3>The visible book</h3></header>
        <dl className="of-facts">
          <Fact name="Best bid" value={priceText(bestBid)} />
          <Fact name="Best ask" value={priceText(bestAsk)} />
          <Fact name="Spread" value={figures?.spread ?? "–"} />
          <Fact name="Visible bids" value={qty(figures?.bid_qty)} />
          <Fact name="Visible asks" value={qty(figures?.ask_qty)} />
          <Fact name="Bids / asks" value={figures?.ratio ?? "–"} />
          <Fact name="Middle" value={figures === null ? "–" : formatMoney(figures.mid, digits + 1)} />
          <Fact name="Microprice" value={figures === null ? "–" : formatMoney(figures.microprice, digits + 1)} />
          <Fact name="Weighted middle" value={figures === null ? "–" : formatMoney(figures.weighted_mid, digits + 1)} />
        </dl>
        {(data?.imbalance ?? []).map(([levels, ratio]) => (
          <div key={levels} className="of-balance">
            <span>{levels === 1 ? "Best price" : `Best ${levels} levels`}</span>
            {ratio === null ? <span className="ui-field-hint">Not that many levels</span> : (
              <>
                <span className="depth-balance" aria-hidden="true"><span style={{ width: `${(Number(ratio) + 1) * 50}%` }} /></span>
                <b className="ui-number">{Number(ratio) > 0 ? `+${ratio}` : ratio.replace("-", "−")}</b>
              </>
            )}
          </div>
        ))}
        <p className="ui-field-hint">+1: only bids rest there. −1: only asks. The microprice is the best bid and ask, each weighted by the quantity on the other side. Orders can be withdrawn at any moment, and why a quantity went away is not known. This is not a forecast.</p>
        <header className="flow-panel-head"><h3>Trading today</h3></header>
        <dl className="of-facts">
          <Fact name="Last price" value={priceText(data?.last)} />
          <Fact name="Last quantity" value={qty(data?.last_qty)} />
          <Fact name="Last trade (IST)" value={time(data?.last_ms)} />
          <Fact name="Volume" value={qty(data?.day_volume)} />
          <Fact name="Open interest" value={qty(data?.open_interest)} />
          <Fact name="Broker's total bids" value={qty(data?.total_buy_qty)} />
          <Fact name="Broker's total asks" value={qty(data?.total_sell_qty)} />
        </dl>
      </section>
    </div>
  );
}

function Fact({ name, value }: { name: string; value: string }) {
  return <div><dt>{name}</dt><dd className="ui-number">{value}</dd></div>;
}

interface RowProps {
  price: string; bid: IndiaLadderRow[1]; ask: IndiaLadderRow[2]; bidTotal: number | null; askTotal: number | null; marks: number; top: number; per: number;
  isBid: boolean; isAsk: boolean; isLast: boolean;
}

/** Drawn again only when something in it changed, so 200 levels stay light. */
const Row = memo(function Row({ price, bid, ask, bidTotal, askTotal, marks, top, per, isBid, isAsk, isLast }: RowProps) {
  const cell = (value: number | null, name: string, kind: string, atLeast: boolean) => {
    const text = value === null ? "?" : value === 0 ? "" : `${(value / per).toLocaleString("en-IN", { maximumFractionDigits: 1 })}${atLeast ? "+" : ""}`;
    return (
      <td className={`ui-number ${value === null ? "is-unknown" : kind}`} style={kind.startsWith("depth") ? share((value ?? 0) / top) : undefined}
        aria-label={value === null ? `${name}: unknown` : value === 0 ? `${name}: none` : atLeast ? `${name}: at least ${text.slice(0, -1)}` : undefined}>{text}</td>
    );
  };
  const about = [isBid && isAsk ? "best bid and ask" : isBid ? "best bid" : isAsk ? "best ask" : "", isLast ? "last traded price" : ""].filter(Boolean);
  return (
    <tr className={isBid || isAsk ? "is-best" : undefined}>
      {cell(bidTotal, "All bids to here", "of-total", (marks & BID_AT_LEAST) !== 0)}
      {cell(bid, "Bids", "depth-bid", (marks & BID_AT_LEAST) !== 0)}
      <th scope="row" className={`ui-number ${isLast ? "is-last" : ""}`} aria-label={[price, ...about].join(", ")}>{price}</th>
      {cell(ask, "Asks", "depth-ask", (marks & ASK_AT_LEAST) !== 0)}
      {cell(askTotal, "All asks to here", "of-total", (marks & ASK_AT_LEAST) !== 0)}
    </tr>
  );
});
