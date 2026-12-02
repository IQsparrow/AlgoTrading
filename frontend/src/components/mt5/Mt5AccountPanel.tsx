import { useCallback, useEffect, useRef, useState } from "react";
import { errorMessage } from "../../api/client";
import { getMt5Deals, getMt5Orders, getMt5Positions, type Mt5Connection, type Mt5Deal, type Mt5Order, type Mt5Position } from "../../api/mt5";
import { formatMoney } from "../../lib/format";
import { istUtcText, plainNumber, sumText, toneOf } from "../../lib/mt5Market";
import { Banner } from "../ui/Banner";
import { Button } from "../ui/Button";
import { DataTable, type TableColumn } from "../ui/DataTable";
import { Tabs } from "../ui/Tabs";

/** How often open positions and pending orders are read while the panel is on screen. */
export const ACCOUNT_POLL_MS = 2000;
const DEAL_PAGE = 50;

type Tab = "positions" | "orders" | "history";

/** A UTC millisecond time as IST text with the UTC time on hover. Orders carry 0 for "none". */
function When({ ms }: { ms: number }) {
  if (ms <= 0) return <span>--</span>;
  const t = istUtcText(ms);
  return <time dateTime={t.iso} title={t.utc}>{t.ist}</time>;
}

const amount = (value: string, places: number) => <span className={`ui-value-${toneOf(value)}`}>{formatMoney(value, places)}</span>;

/** An IST calendar day as the start or end instant, in UTC. */
function istDayIso(day: string, end: boolean): string {
  return new Date(`${day}${end ? "T23:59:59" : "T00:00:00"}+05:30`).toISOString();
}

/**
 * The account at a glance, read-only: balance and equity, then open positions, pending orders and the
 * deal history. Nothing here can place, change or close an order. Positions and orders follow the bridge's
 * check-ins; an empty list is an empty list on the account.
 */
export function Mt5AccountPanel({ connection }: { connection: Mt5Connection }) {
  const [tab, setTab] = useState<Tab>("positions");
  const [positions, setPositions] = useState<Mt5Position[] | null>(null);
  const [orders, setOrders] = useState<Mt5Order[] | null>(null);
  const [error, setError] = useState("");
  const [deals, setDeals] = useState<Mt5Deal[] | null>(null);
  const [dealTotal, setDealTotal] = useState(0);
  const [dealError, setDealError] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [offset, setOffset] = useState(0);
  const inFlight = useRef(false);
  const id = connection.id;
  const account = connection.account;
  const currency = account?.currency ?? "";

  const readLive = useCallback(async () => {
    if (inFlight.current) return;
    inFlight.current = true;
    try {
      const [p, o] = await Promise.all([getMt5Positions(id), getMt5Orders(id)]);
      setPositions(p.items);
      setOrders(o.items);
      setError("");
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      inFlight.current = false;
    }
  }, [id]);

  useEffect(() => {
    setPositions(null);
    setOrders(null);
    void readLive();
    const timer = window.setInterval(() => {
      if (document.visibilityState !== "hidden") void readLive();
    }, ACCOUNT_POLL_MS);
    return () => window.clearInterval(timer);
  }, [readLive]);

  const readDeals = useCallback(async () => {
    setDealError("");
    try {
      const page = await getMt5Deals(id, {
        from: from === "" ? undefined : istDayIso(from, false),
        to: to === "" ? undefined : istDayIso(to, true),
        limit: DEAL_PAGE,
        offset,
      });
      setDeals(page.items);
      setDealTotal(page.total);
    } catch (err) {
      setDealError(errorMessage(err));
      setDeals([]);
    }
  }, [id, from, to, offset]);

  // Deals are read when the History tab is open, and again when the bridge's total changes.
  useEffect(() => {
    if (tab === "history") void readDeals();
  }, [tab, readDeals, connection.deals_total]);

  const positionColumns: TableColumn<Mt5Position>[] = [
    { key: "symbol", label: "Symbol", render: (p) => p.symbol },
    { key: "side", label: "Side", render: (p) => p.side.toUpperCase() },
    { key: "volume", label: "Volume", numeric: true, render: (p) => plainNumber(p.volume) },
    { key: "open", label: "Open price", numeric: true, render: (p) => p.price_open },
    { key: "current", label: "Price", numeric: true, render: (p) => p.price_current },
    { key: "sl", label: "SL", numeric: true, render: (p) => (Number(p.sl) === 0 ? "--" : p.sl) },
    { key: "tp", label: "TP", numeric: true, render: (p) => (Number(p.tp) === 0 ? "--" : p.tp) },
    { key: "swap", label: "Swap", numeric: true, render: (p) => amount(p.swap, 2) },
    { key: "profit", label: "Profit", numeric: true, render: (p) => amount(p.profit, 2) },
    { key: "opened", label: "Opened", render: (p) => <When ms={p.time_msc} /> },
    { key: "ticket", label: "Ticket", numeric: true, render: (p) => String(p.ticket) },
  ];
  const orderColumns: TableColumn<Mt5Order>[] = [
    { key: "symbol", label: "Symbol", render: (o) => o.symbol },
    { key: "type", label: "Type", render: (o) => o.type.replace(/_/g, " ").toUpperCase() },
    { key: "volume", label: "Volume", numeric: true, render: (o) => plainNumber(o.volume) },
    { key: "price", label: "Price", numeric: true, render: (o) => o.price },
    { key: "sl", label: "SL", numeric: true, render: (o) => (Number(o.sl) === 0 ? "--" : o.sl) },
    { key: "tp", label: "TP", numeric: true, render: (o) => (Number(o.tp) === 0 ? "--" : o.tp) },
    { key: "placed", label: "Placed", render: (o) => <When ms={o.time_setup_msc} /> },
    { key: "expires", label: "Expires", render: (o) => <When ms={o.expiration} /> },
    { key: "ticket", label: "Ticket", numeric: true, render: (o) => String(o.ticket) },
  ];
  const dealColumns: TableColumn<Mt5Deal>[] = [
    { key: "time", label: "Time", render: (d) => <When ms={d.time_msc} /> },
    { key: "symbol", label: "Symbol", render: (d) => (d.symbol === "" ? "--" : d.symbol) },
    { key: "type", label: "Type", render: (d) => d.type.replace(/_/g, " ").toUpperCase() },
    { key: "entry", label: "Entry", render: (d) => d.entry.toUpperCase() },
    { key: "volume", label: "Volume", numeric: true, render: (d) => plainNumber(d.volume) },
    { key: "price", label: "Price", numeric: true, render: (d) => d.price },
    { key: "commission", label: "Commission", numeric: true, render: (d) => amount(d.commission, 2) },
    { key: "swap", label: "Swap", numeric: true, render: (d) => amount(d.swap, 2) },
    { key: "profit", label: "Profit", numeric: true, render: (d) => amount(d.profit, 2) },
    { key: "ticket", label: "Ticket", numeric: true, render: (d) => String(d.ticket) },
  ];

  const floating = positions && positions.length > 0 ? sumText(positions.map((p) => p.profit)) : null;
  const pages = Math.max(1, Math.ceil(dealTotal / DEAL_PAGE));
  const page = Math.floor(offset / DEAL_PAGE) + 1;

  return (
    <section className="ui-card mt5-account" aria-label="Account">
      <h3>Account <span className="ui-field-hint">read-only</span></h3>
      {account === null ? (
        <p className="ui-field-hint">The bridge has not reported the account yet.</p>
      ) : (
        <dl className="mt5-balance">
          <div><dt>Balance</dt><dd>{formatMoney(account.balance, 2)} {currency}</dd></div>
          <div><dt>Equity</dt><dd>{formatMoney(account.equity, 2)} {currency}</dd></div>
          {account.margin !== undefined && <div><dt>Margin</dt><dd>{formatMoney(account.margin, 2)} {currency}</dd></div>}
          {account.margin_free !== undefined && <div><dt>Free margin</dt><dd>{formatMoney(account.margin_free, 2)} {currency}</dd></div>}
          {account.margin_level !== undefined && Number(account.margin_level) > 0 && <div><dt>Margin level</dt><dd>{formatMoney(account.margin_level, 2)}%</dd></div>}
          {floating !== null && <div><dt>Open profit</dt><dd>{amount(floating, 2)} {currency}</dd></div>}
        </dl>
      )}

      <Tabs label="Account tabs" value={tab} onChange={(next) => setTab(next as Tab)} items={[
        { id: "positions", label: `Positions${positions ? ` (${positions.length})` : ""}` },
        { id: "orders", label: `Pending orders${orders ? ` (${orders.length})` : ""}` },
        { id: "history", label: "History" },
      ]} />

      {error !== "" && <Banner tone="danger" text={error} action={{ label: "Retry", onClick: () => void readLive() }} />}

      {tab === "positions" && (
        <DataTable label="Open positions" dense rows={positions ?? []} loading={positions === null && error === ""} rowKey={(p) => String(p.ticket)}
          columns={positionColumns} emptyMessage="No open positions on this account." />
      )}
      {tab === "orders" && (
        <DataTable label="Pending orders" dense rows={orders ?? []} loading={orders === null && error === ""} rowKey={(o) => String(o.ticket)}
          columns={orderColumns} emptyMessage="No pending orders on this account." />
      )}
      {tab === "history" && (
        <>
          <div className="mt5-range">
            <label>From (IST)<input type="date" aria-label="History from (IST)" value={from} onChange={(e) => { setFrom(e.target.value); setOffset(0); }} /></label>
            <label>To (IST)<input type="date" aria-label="History to (IST)" value={to} onChange={(e) => { setTo(e.target.value); setOffset(0); }} /></label>
            <Button onClick={() => { setFrom(""); setTo(""); setOffset(0); }} disabled={from === "" && to === ""}>All dates</Button>
            <span className="ui-field-hint">{dealTotal.toLocaleString("en-US")} deals{connection.deals_total != null ? ` of ${connection.deals_total.toLocaleString("en-US")} on the account` : ""}</span>
          </div>
          <DataTable label="Deal history" dense rows={deals ?? []} loading={deals === null && dealError === ""} error={dealError} onRetry={() => void readDeals()}
            rowKey={(d) => String(d.ticket)} columns={dealColumns} emptyMessage="No deals in this range." />
          {dealTotal > DEAL_PAGE && (
            <div className="mt5-range">
              <Button onClick={() => setOffset(Math.max(0, offset - DEAL_PAGE))} disabled={offset === 0}>Newer</Button>
              <span className="ui-field-hint">Page {page} of {pages}</span>
              <Button onClick={() => setOffset(offset + DEAL_PAGE)} disabled={page >= pages}>Older</Button>
            </div>
          )}
        </>
      )}
    </section>
  );
}
