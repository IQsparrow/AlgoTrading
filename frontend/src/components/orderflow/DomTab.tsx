import { useEffect, useMemo, useState, type CSSProperties } from "react";
import type { FeedInstrument } from "../../api/orderflowFeed";
import { openDom, type Ladder, type LinkState } from "../../api/orderflowSocket";
import { formatMoney } from "../../lib/format";
import { istClock } from "../../lib/orderflow";
import { InlineNote } from "../ui/InlineNote";
import { SelectField } from "../ui/SelectField";
import { signed } from "./text";

const ROWS = [1, 2, 5, 10, 20, 50, 100];
const HALVES = [10, 15, 25, 40];
const MINUTES = [1, 5, 15, 60, 240];
const share = (value: number): CSSProperties => ({ "--share": value.toFixed(3) }) as CSSProperties;

/** The price ladder: what rests and what traded at each price near the market (OF-503). Read only: there is no order button here. */
export function DomTab({ instrument, replay }: { instrument: FeedInstrument; replay?: string }) {
  const tick = Number(instrument.tick_size);
  const step = Number(instrument.step_size);
  const base = instrument.base_asset;
  const [row, setRow] = useState(1);
  const [half, setHalf] = useState(15);
  const [minutes, setMinutes] = useState(15);
  const [link, setLink] = useState<LinkState>({ connected: false, text: "" });
  const [ladder, setLadder] = useState<Ladder | null>(null);
  const [best, setBest] = useState<[number, number] | null>(null);

  useEffect(() => {
    setLadder(null);
    return openDom(instrument.instrument_id, { row, half, minutes }, (message) => {
      if (message.ladder !== null) setLadder(message.ladder);
      setBest(message.best);
    }, (state) => {
      setLink(state);
      if (!state.connected) setLadder(null); // never leave old quantities on screen as if they were current
    }, replay);
  }, [instrument.instrument_id, replay, row, half, minutes]);

  const digits = instrument.tick_size.split(".")[1]?.length ?? 0;
  const priceText = (ticks: number) => formatMoney((ticks * tick).toFixed(digits));
  const qty = (steps: number | null) => (steps === null ? "?" : steps === 0 ? "" : (steps * step).toLocaleString("en-US", { maximumFractionDigits: 3 }));
  const rows = ladder?.rows ?? null;
  const top = useMemo(() => ({
    rest: Math.max(1, ...(rows ?? []).flatMap((r) => [r[1] ?? 0, r[2] ?? 0])),
    traded: Math.max(1, ...(rows ?? []).flatMap((r) => [r[3], r[4]])),
  }), [rows]);
  const at = (price: number | undefined) => (price === undefined ? null : Math.floor(price / row));
  const [bidRow, askRow] = [at(best?.[0]), at(best?.[1])];
  const unknown = rows?.some((r) => r[1] === null || r[2] === null) ?? false;
  const cell = (value: number | null, largest: number, kind: string, name: string) => (
    <td className={`ui-number ${value === null ? "is-unknown" : kind}`} style={share((value ?? 0) / largest)} aria-label={value === null ? `${name}: unknown` : value === 0 ? `${name}: none` : undefined}>{qty(value)}</td>
  );
  return (
    <div className="of-dom">
      <section className="flow-panel" aria-label="Price ladder">
        <header className="flow-panel-head of-controls">
          <h3>Price ladder</h3>
          <SelectField label="Price row" value={String(row)} onValueChange={(v) => setRow(Number(v))} options={ROWS.map((r) => ({ value: String(r), label: (r * tick).toFixed(digits) }))} />
          <SelectField label="Rows each side" value={String(half)} onValueChange={(v) => setHalf(Number(v))} options={HALVES.map((n) => ({ value: String(n) }))} />
          <SelectField label="Traded over" value={String(minutes)} onValueChange={(v) => setMinutes(Number(v))} options={MINUTES.map((m) => ({ value: String(m), label: m === 1 ? "This minute" : m < 60 ? `${m} minutes` : m === 60 ? "1 hour" : `${m / 60} hours` }))} />
        </header>
        {link.text !== "" && <InlineNote tone="warn" text={link.text} />}
        {ladder === null && link.text === "" && <p className="ui-field-hint" role="status">Loading the ladder…</p>}
        {ladder !== null && rows === null && <InlineNote tone="warn" text="There is no proven order book right now, so no quantities are shown." />}
        {rows !== null && (
          <div className="ui-table-box ui-table-dense" role="region" aria-label="Ladder" tabIndex={0}>
            <table className="ui-table of-ladder">
              <caption className="sr-only">Resting and traded quantity at each price, highest price first</caption>
              <thead><tr><th scope="col" className="ui-number">Sold</th><th scope="col" className="ui-number">Bids</th><th scope="col" className="ui-number">Price</th><th scope="col" className="ui-number">Asks</th><th scope="col" className="ui-number">Bought</th></tr></thead>
              <tbody>
                {rows.map(([n, bid, ask, buy, sell]) => (
                  <tr key={n} className={n === bidRow || n === askRow ? "is-best" : undefined}>
                    {cell(sell, top.traded, "of-sold", "Sold")}
                    {cell(bid, top.rest, "depth-bid", "Bids")}
                    <th scope="row" className="ui-number" aria-label={`${priceText(n * row)}${n === bidRow && n === askRow ? ", best bid and ask" : n === bidRow ? ", best bid" : n === askRow ? ", best ask" : ""}`}>{priceText(n * row)}</th>
                    {cell(ask, top.rest, "depth-ask", "Asks")}
                    {cell(buy, top.traded, "of-bought", "Bought")}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <p className="ui-field-hint">
          Bids and asks: resting now, in {base}. Sold and bought: traded by aggressive sellers and buyers{ladder?.traded_since != null && ` since ${istClock(new Date(ladder.traded_since).toISOString())} IST`}
          {ladder !== null && rows !== null && !ladder.traded_complete && ", but the feed did not cover all of that time"}.
          {row > 1 && " A row begins at the price shown."}
          {unknown && " A question mark is a price outside the range the exchange sent: unknown, not empty."}
        </p>
      </section>

      <section className="flow-panel" aria-label="Book balance">
        <header className="flow-panel-head"><h3>Balance of the book</h3></header>
        <dl className="of-facts">
          <div><dt>Best bid</dt><dd className="ui-number">{best === null ? "–" : priceText(best[0])}</dd></div>
          <div><dt>Best ask</dt><dd className="ui-number">{best === null ? "–" : priceText(best[1])}</dd></div>
          <div><dt>Spread</dt><dd className="ui-number">{best === null ? "–" : ((best[1] - best[0]) * tick).toFixed(digits)}</dd></div>
        </dl>
        {(ladder?.imbalance ?? []).map(([levels, ratio]) => (
          <div key={levels} className="of-balance">
            <span>Best {levels} levels</span>
            {ratio === null ? <span className="ui-field-hint">Not known that far</span> : (
              <>
                <span className="depth-balance" aria-hidden="true"><span style={{ width: `${(Number(ratio) + 1) * 50}%` }} /></span>
                <b className="ui-number">{signed(ratio)}</b>
              </>
            )}
          </div>
        ))}
        <p className="ui-field-hint">+1: only bids rest there. −1: only asks. 0: the same on both sides. Resting orders can be withdrawn at any moment, so this is not a forecast.</p>
      </section>
    </div>
  );
}
