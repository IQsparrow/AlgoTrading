import { useCallback, useEffect, useState } from "react";
import { errorMessage } from "../api/client";
import { getHome, type ForexHome, type HomeAutomation, type HomeSummary, type IndiaHome } from "../api/home";
import { accountKind } from "../lib/mt5";
import { useSelectedConnection } from "../lib/mt5Selected";
import { getMt5Quotes, getMt5Watch, type Mt5QuoteRow } from "../api/mt5";
import { formatIstDate, formatMoney } from "../lib/format";
import { curveChange, curveShape, homeSentence } from "../lib/home";
import { secondsLeft } from "../lib/mt5Bots";
import type { MarketId } from "../lib/nav";
import { loadWatchlists } from "../lib/watchlistStore";
import { HomeStart } from "./HomeStart";
import { useMt5Approvals } from "./mt5/useMt5Bots";
import { Button } from "./ui/Button";
import { EmptyState } from "./ui/EmptyState";
import { HelpTip } from "./ui/HelpTip";
import { InlineNote } from "./ui/InlineNote";
import { KpiCard } from "./ui/KpiCard";
import { Delta, Money } from "./ui/Money";
import { StatusPill } from "./ui/StatusPill";

/** Where a Home link goes: a menu item of this market, and a tab in it. */
export type HomeTarget = "automation" | "markets" | "chart" | "connections" | "activity" | "strategies" | "backtests";

interface Props {
  market: MarketId;
  onGo: (target: HomeTarget) => void;
  userId?: string | null;
}

const REFRESH_MS = 15_000;
const CURVE_W = 600;
const CURVE_H = 160;

const CURVE_NOTE = {
  closed_trades: "Each day's end: the money put in plus the net result of the trades closed by then. Today: live equity, open positions at their current price.",
  deals: "Each day's end: the reported balance less every deal after it (profit, swap, commission and deposits). Today: the reported equity.",
};

/** The first screen of each market (docs/30 section 3.6, UX-1b): what runs, what waits, four numbers, a curve, the lists. */
export function HomeScreen({ market, onGo, userId = null }: Props) {
  const [connectionId] = useSelectedConnection(userId);
  const [summary, setSummary] = useState<HomeSummary | null>(null);
  const [error, setError] = useState("");

  const load = useCallback(() => {
    const asked = market === "forex" && connectionId !== ""
      // A remembered connection that has since been deleted is not found: then the server picks one.
      ? getHome(market, connectionId).catch(() => getHome(market))
      : getHome(market);
    asked
      .then((s) => { setSummary(s); setError(""); })
      .catch((err: unknown) => setError(errorMessage(err)));
  }, [market, connectionId]);

  useEffect(() => {
    setSummary(null);
    load();
    const timer = window.setInterval(load, REFRESH_MS);
    return () => window.clearInterval(timer);
  }, [load]);

  const shown = summary !== null && summary.market === market ? summary : null;
  return (
    <div className="home-page">
      <div className="ui-heading-row">
        <h2>Home</h2>
        <HelpTip label="Home">What is running and what is waiting in this market. It refreshes every 15 seconds; nothing here places an order.</HelpTip>
      </div>
      {error !== "" && <InlineNote tone="danger" text={`Could not read the summary: ${error}`} action={{ label: "Retry", onClick: load }} />}
      <p className="home-sentence" role="status" aria-live="polite">{shown ? homeSentence(shown) : error === "" ? "Reading the summary..." : ""}</p>
      {shown && <HomeStart summary={shown} userId={userId} onGo={onGo} />}
      {shown?.market === "india" && <IndiaTiles s={shown} />}
      {shown?.market === "forex" && <ForexTiles s={shown} />}
      {shown === null && error === "" && <div className="home-tiles">{[0, 1, 2, 3].map((i) => <KpiCard key={i} label="..." value="" context="" loading />)}</div>}
      {shown && (
        <div className="home-grid">
          <Curve s={shown} />
          <section className="ui-card home-card" aria-label="Automation">
            <div className="home-card-head"><h3>{market === "india" ? "Deployments" : "Bots"}</h3>
              <Button variant="ghost" onClick={() => onGo("automation")}>Open</Button></div>
            <AutomationList items={shown.automation} market={market} />
          </section>
          {market === "forex" && <Approvals />}
          {shown.market === "forex"
            ? <ForexWatch s={shown} onGo={onGo} />
            : <IndiaWatch onGo={onGo} />}
        </div>
      )}
    </div>
  );
}

function IndiaTiles({ s }: { s: IndiaHome }) {
  const t = s.tiles;
  return (
    <div className="home-tiles">
      <KpiCard label="Paper equity" value={t.equity === null ? "--" : <Money value={t.equity} />} context={`${s.accounts === 1 ? "1 paper account" : `${s.accounts} paper accounts`}, INR`} />
      <KpiCard label="Closed today" value={t.closed_today === null ? "--" : <Delta value={t.closed_today} />} context="Net of costs, this IST day" />
      <KpiCard label="Open positions" value={String(t.open_positions)} context="Across paper accounts" />
      <KpiCard label="Running" value={String(t.running)} context={`of ${s.automation.length} deployments`} />
    </div>
  );
}

function ForexTiles({ s }: { s: ForexHome }) {
  const t = s.tiles;
  const cur = s.currency ?? "";
  const demo = ` · ${accountKind(s.is_demo).text}`;
  const account = s.connection_label ? [`${s.connection_label}${demo}`, cur].filter(Boolean).join(", ") : "No MT5 account";
  return (
    <div className="home-tiles">
      <KpiCard label="Balance" value={t.balance === null ? "--" : <Money value={t.balance} />} context={account} />
      <KpiCard label="Equity" value={t.equity === null ? "--" : <Money value={t.equity} />} context={t.floating === null ? "No open positions" : `Open result ${t.floating} ${cur}`.trim()} />
      <KpiCard label="Today" value={t.today === null ? "--" : <Delta value={t.today} />} context="Equity against the UTC day's first balance" />
      <KpiCard label="Open positions" value={String(t.open_positions)} context={`${t.running} of ${s.automation.length} bots running`} />
    </div>
  );
}

function Curve({ s }: { s: HomeSummary }) {
  const shape = curveShape(s.curve.points, CURVE_W, CURVE_H);
  const first = s.curve.points[0];
  const last = s.curve.points[s.curve.points.length - 1];
  return (
    <section className={`ui-card home-card home-curve${shape === null ? " is-empty" : ""}`} aria-label="Equity curve">
      <div className="home-card-head">
        <div className="ui-heading-row"><h3>Equity, last 30 days</h3><HelpTip label="How the curve is made">{CURVE_NOTE[s.curve.basis]}</HelpTip></div>
        {shape && <Delta value={curveChange(shape.first, shape.last)} />}
      </div>
      {shape === null ? (
        <p className="ui-field-hint">Not enough history to draw a line yet.</p>
      ) : (
        <figure className={`home-curve-figure ${Number(last.value) >= Number(first.value) ? "is-up" : "is-down"}`}>
          <svg viewBox={`0 0 ${CURVE_W} ${CURVE_H}`} preserveAspectRatio="none" role="img"
            aria-label={`Equity from ${formatMoney(first.value)} on ${first.day} to ${formatMoney(last.value)} on ${last.day}; lowest ${formatMoney(shape.min)}, highest ${formatMoney(shape.max)}.`}>
            <path className="home-curve-area" d={shape.area} />
            <path className="home-curve-line" d={shape.line} vectorEffect="non-scaling-stroke" />
          </svg>
          <figcaption className="home-curve-axis">
            <span>{formatIstDate(first.day)}</span>
            <span className="ui-number">low {formatMoney(shape.min)} · high {formatMoney(shape.max)}</span>
            <span>{formatIstDate(last.day)}</span>
          </figcaption>
        </figure>
      )}
    </section>
  );
}

function pill(status: string) {
  if (status === "running" || status === "paused" || status === "stopped") return <StatusPill state={status} />;
  if (status === "starting") return <StatusPill tone="amber">Starting</StatusPill>;
  return <StatusPill tone="red">Error</StatusPill>;
}

function AutomationList({ items, market }: { items: HomeAutomation[]; market: MarketId }) {
  if (items.length === 0) return <EmptyState message={market === "india" ? "No deployments yet." : "No bots yet."} />;
  return (
    <ul className="home-list">
      {items.slice(0, 8).map((a) => (
        <li key={a.id}>
          <div className="home-list-main"><strong>{a.name}</strong><span className="ui-field-hint">{a.symbol} · {a.where}{a.mode === "paper-live" ? " · live paper" : a.mode === "auto" ? " · auto" : a.mode === "approval" ? " · approval" : ""}</span></div>
          {pill(a.status)}
        </li>
      ))}
      {items.length > 8 && <li className="ui-field-hint">and {items.length - 8} more</li>}
    </ul>
  );
}

function Approvals() {
  const { items, error } = useMt5Approvals(true);
  const [now, setNow] = useState(() => Date.now());
  const waiting = items.filter((a) => secondsLeft(a.expires_at, now) > 0);
  useEffect(() => {
    if (waiting.length === 0) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [waiting.length]);
  return (
    <section className="ui-card home-card" aria-label="Approvals">
      <div className="home-card-head"><h3>Waiting for approval</h3></div>
      {error !== "" && <InlineNote tone="danger" text={error} />}
      {waiting.length === 0 ? <p className="ui-field-hint">Nothing is waiting.</p> : (
        <>
          <ul className="home-list">
            {waiting.map((a) => (
              <li key={a.id}>
                <div className="home-list-main"><strong>{a.label || a.symbol}</strong>
                  <span className="ui-field-hint">{a.action === "exit" ? "close its position" : `${a.plan.side ?? "buy"} ${a.symbol}`}</span></div>
                <span className="ui-number">{secondsLeft(a.expires_at, now)} s</span>
              </li>
            ))}
          </ul>
          <p className="ui-field-hint">Approve or reject with the bell at the top. Each order is dropped after 60 seconds.</p>
        </>
      )}
    </section>
  );
}

function ForexWatch({ s, onGo }: { s: ForexHome; onGo: (t: HomeTarget) => void }) {
  const [rows, setRows] = useState<Mt5QuoteRow[] | null>(null);
  const [symbols, setSymbols] = useState<string[]>([]);
  const id = s.connection_id;
  useEffect(() => {
    if (id === null) return;
    let gone = false;
    const read = () => {
      getMt5Watch(id).then((w) => !gone && setSymbols(w.symbols)).catch(() => undefined);
      getMt5Quotes(id).then((q) => !gone && setRows(q.items)).catch(() => !gone && setRows([]));
    };
    read();
    const timer = window.setInterval(read, 5000);
    return () => { gone = true; window.clearInterval(timer); };
  }, [id]);
  const quote = (sym: string) => rows?.find((r) => r.symbol === sym);
  return (
    <section className="ui-card home-card" aria-label="Watch list">
      <div className="home-card-head"><h3>Watch list</h3><Button variant="ghost" onClick={() => onGo("markets")}>Open</Button></div>
      {symbols.length === 0 ? <p className="ui-field-hint">{id === null ? "No MT5 connection." : "No symbols watched. Add them on Markets."}</p> : (
        <ul className="home-list">
          {symbols.slice(0, 10).map((sym) => {
            const q = quote(sym);
            return (
              <li key={sym}>
                <strong>{sym}</strong>
                <span className="ui-number home-quote">{q?.bid ?? "--"} / {q?.ask ?? "--"}</span>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

function IndiaWatch({ onGo }: { onGo: (t: HomeTarget) => void }) {
  const { state } = loadWatchlists(window.localStorage);
  const list = state.lists.find((l) => l.id === state.activeId) ?? state.lists[0];
  return (
    <section className="ui-card home-card" aria-label="Watch list">
      <div className="home-card-head"><h3>{list ? list.name : "Watch list"}</h3><Button variant="ghost" onClick={() => onGo("markets")}>Open</Button></div>
      {!list || list.items.length === 0 ? <p className="ui-field-hint">No instruments watched. Add them on Markets, Watchlist.</p> : (
        <ul className="home-list">
          {list.items.slice(0, 10).map((i) => (
            <li key={i.id}><strong>{i.symbol}</strong><span className="ui-field-hint">{i.exchange} · {i.segment}</span></li>
          ))}
          {list.items.length > 10 && <li className="ui-field-hint">and {list.items.length - 10} more</li>}
        </ul>
      )}
    </section>
  );
}
