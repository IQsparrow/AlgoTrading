import { useState } from "react";
import { errorMessage } from "../../api/client";
import {
  deleteMt5Deployment, pauseMt5Deployment, startMt5Deployment, stopMt5Deployment,
  type Mt5BotTrade, type Mt5Connection, type Mt5Decision,
} from "../../api/mt5";
import { chartHref } from "../../lib/mt5Chart";
import { encodeTlb } from "../../lib/mt5Tlb";
import { canStart, isLive, MODE_TEXT, moneyTone, OUTCOME_TEXT, rulesHeld, signedMoney, STATUS_TEXT, valueRows } from "../../lib/mt5Bots";
import { istUtcTextIso } from "../../lib/mt5Market";
import { trim } from "../../lib/mt5Orders";
import { Badge } from "../ui/Badge";
import { Banner } from "../ui/Banner";
import { Button } from "../ui/Button";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { DataTable, type TableColumn } from "../ui/DataTable";
import { KpiCard } from "../ui/KpiCard";
import { Tabs } from "../ui/Tabs";
import { Mt5OrdersLog } from "./Mt5OrdersLog";
import { useMt5BotPage } from "./useMt5Bots";

const timeCell = (iso: string) => {
  const t = istUtcTextIso(iso);
  return <time dateTime={iso} title={t.utc}>{t.ist}</time>;
};

const decisionColumns: TableColumn<Mt5Decision>[] = [
  { key: "bar", label: "Bar (opened)", render: (d) => timeCell(d.bar_time) },
  {
    key: "outcome", label: "Decision", render: (d) => (
      <Badge variant={d.outcome === "enter_long" || d.outcome === "enter_short" || d.outcome === "exit" ? "reviewed" : d.outcome === "error" ? "review" : "status"}>
        {OUTCOME_TEXT[d.outcome]}
      </Badge>
    ),
  },
  { key: "reason", label: "Reason", render: (d) => d.reason },
  {
    key: "values", label: "Values at the bar", render: (d) => (
      <span className="mt5-values">
        {valueRows(d).map((v) => <span key={v.name}>{v.name} {v.value} </span>)}
        {rulesHeld(d).length > 0 && <em>rules true: {rulesHeld(d).join(", ")}</em>}
      </span>
    ),
  },
  { key: "order", label: "Order", render: (d) => (d.order_id === null ? "--" : d.order_id.slice(0, 8)) },
];

const tradeColumns = (currency: string): TableColumn<Mt5BotTrade>[] => [
  { key: "opened", label: "Opened", render: (t) => timeCell(t.opened_at) },
  { key: "closed", label: "Closed", render: (t) => (t.closed_at === null ? "open" : timeCell(t.closed_at)) },
  { key: "side", label: "Side", render: (t) => t.side },
  { key: "volume", label: "Lots", numeric: true, render: (t) => t.volume },
  { key: "open", label: "In", numeric: true, render: (t) => t.open_price },
  { key: "close", label: "Out", numeric: true, render: (t) => t.close_price ?? "--" },
  { key: "swap", label: "Swap", numeric: true, render: (t) => t.swap },
  { key: "commission", label: "Commission", numeric: true, render: (t) => t.commission },
  { key: "net", label: `Net (${currency})`, numeric: true, render: (t) => <span className={`ui-value-${moneyTone(t.net)}`}>{signedMoney(t.net, "")}</span> },
];

interface Props {
  connection: Mt5Connection;
  deploymentId: string;
  onBack: () => void;
  /** A bot was started, paused, stopped or deleted. */
  onChanged: () => void;
}

/** One bot: its state and controls, a decision for each closed bar with the values behind it, its orders and its results. */
export function Mt5BotPage({ connection, deploymentId, onBack, onChanged }: Props) {
  const page = useMt5BotPage(connection.id, deploymentId);
  const [tab, setTab] = useState("decisions");
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [confirm, setConfirm] = useState<"stop" | "delete" | null>(null);
  const d = page.detail;

  async function run(name: string, call: () => Promise<unknown>, after?: () => void) {
    setBusy(name);
    setError("");
    try {
      await call();
      setConfirm(null);
      await page.reload();
      onChanged();
      after?.();
    } catch (err) {
      setError(errorMessage(err));
      setConfirm(null);
    } finally {
      setBusy("");
    }
  }

  if (d === null) {
    return (
      <section aria-label="Bot">
        <Button onClick={onBack}>Back to bots</Button>
        {page.error !== "" ? <Banner tone="danger" text={page.error} /> : <p role="status">Loading the bot...</p>}
      </section>
    );
  }
  const currency = page.results?.currency ?? connection.account?.currency ?? "";
  return (
    <section className="mt5-bot-page" aria-label="Bot">
      <div className="mt5-bot-head">
        <Button onClick={onBack}>Back to bots</Button>
        <h3>{d.label || `${d.strategy_name ?? "Strategy"} on ${d.symbol}`}</h3>
        <Badge variant={d.status === "running" ? "reviewed" : d.status === "error" ? "review" : "status"}>{STATUS_TEXT[d.status]}</Badge>
        <Badge variant="paper">DEMO</Badge>
      </div>
      <p className="ui-field-hint">
        {d.strategy_name ?? "Strategy"} version {d.strategy_version ?? "?"} on {d.symbol}, {d.timeframe}. {MODE_TEXT[d.mode]}.{" "}
        Size: {d.sizing.method === "fixed_lots" ? `${d.sizing.value} lots` : `${d.sizing.value}% of the balance at risk`}.{" "}
        At most {d.limits.max_open_positions} open
        {d.limits.max_trades_per_day !== null && `, ${d.limits.max_trades_per_day} trades a day`}
        {d.limits.daily_loss_limit !== null && `, daily loss limit ${d.limits.daily_loss_limit} ${currency}`}. When stopped: {d.on_stop === "close" ? "closes its positions" : "keeps its positions"}.
      </p>
      {d.status_note !== "" && <p role="status">{d.status_note}</p>}
      {d.gap !== null && <Banner tone="warn" text={`Bars are missing from ${istUtcTextIso(d.gap.from).ist}. Entries are paused until history fills the gap.`} />}
      {d.open_positions.length > 0 && (
        <p>
          Open: {d.open_positions.map((p) => `${p.side} ${trim(p.volume)} at ${p.price_open} (profit ${p.profit} ${currency})`).join("; ")}
        </p>
      )}
      <div className="mt5-bot-actions">
        {canStart(d.status) && <Button variant="primary" busy={busy === "start"} onClick={() => void run("start", () => startMt5Deployment(connection.id, d.id))}>{d.status === "paused" ? "Resume" : "Start"}</Button>}
        {(d.status === "running" || d.status === "starting") && <Button busy={busy === "pause"} onClick={() => void run("pause", () => pauseMt5Deployment(connection.id, d.id))}>Pause</Button>}
        {isLive(d.status) && <Button variant="danger" onClick={() => setConfirm("stop")}>Stop</Button>}
        {!isLive(d.status) && <Button onClick={() => setConfirm("delete")}>Delete</Button>}
        <Button onClick={() => window.open(chartHref({ connection: connection.id, symbol: d.symbol, timeframe: d.timeframe, ...(d.signal_model ? { tlb: encodeTlb(d.signal_model) } : {}) }), "_blank", "noopener")}>Show on chart</Button>
      </div>
      {error !== "" && <Banner tone="danger" text={error} />}
      {page.error !== "" && <Banner tone="danger" text={page.error} />}

      <Tabs label="Bot details" value={tab} onChange={setTab} items={[
        { id: "decisions", label: "Decisions" }, { id: "orders", label: "Orders" }, { id: "results", label: "Results" }, { id: "events", label: "Events" },
      ]} />
      {tab === "decisions" && (
        <DataTable label="Decisions, one for each closed bar" columns={decisionColumns} rows={page.decisions ?? []} rowKey={(r) => r.id} loading={page.decisions === null}
          emptyMessage="No bar has closed since this bot started running." dense />
      )}
      {tab === "orders" && <Mt5OrdersLog log={{ items: page.orders, total: page.orders?.length ?? 0, error: page.error, reload: page.reload, busy: false }} />}
      {tab === "results" && (
        page.results === null ? <p role="status">Loading results...</p> : (
          <div>
            <div className="mt5-kpis">
              <KpiCard label="Closed trades" value={String(page.results.trades)} context={`${page.results.open_trades} still open`} />
              <KpiCard label="Win rate" value={page.results.win_rate === null ? "--" : `${page.results.win_rate}%`} context={`${page.results.wins} wins, ${page.results.losses} losses`} />
              <KpiCard label="Profit" value={signedMoney(page.results.profit, currency)} context="After swap and commission" />
              <KpiCard label="Largest loss" value={page.results.largest_loss} context={currency} />
              <KpiCard label="Swap" value={page.results.swap} context={currency} />
              <KpiCard label="Commission" value={page.results.commission} context={currency} />
              <KpiCard label="Today" value={signedMoney(page.results.today, currency)} context="Closed today (UTC) plus open" />
            </div>
            <p className="ui-field-hint">From the stored deals of this bot's positions. Swap and commission are included in the profit.</p>
            <DataTable label="Trades" columns={tradeColumns(currency)} rows={page.results.items} rowKey={(t) => String(t.position_id)}
              emptyMessage="This bot has no trades yet." dense />
          </div>
        )
      )}
      {tab === "events" && (
        d.events.length === 0 ? <p>Nothing has happened to this bot yet.</p> : (
          <ul className="mt5-events">{d.events.map((e, i) => <li key={`${e.at}-${i}`}>{timeCell(e.at)} {e.text}</li>)}</ul>
        )
      )}

      <ConfirmDialog open={confirm === "stop"} title="Stop this bot?" confirmLabel="Stop" busy={busy === "stop"}
        consequence={d.on_stop === "close" ? "The bot stops and a close order is sent for each of its open positions." : "The bot stops. Its open positions stay open, with their stops at the broker."}
        onConfirm={() => void run("stop", () => stopMt5Deployment(connection.id, d.id))} onClose={() => setConfirm(null)} />
      <ConfirmDialog open={confirm === "delete"} title="Delete this bot?" confirmLabel="Delete" busy={busy === "delete"}
        consequence="The bot and its decisions are deleted. Its orders stay in the orders log."
        onConfirm={() => void run("delete", () => deleteMt5Deployment(connection.id, d.id), onBack)} onClose={() => setConfirm(null)} />
    </section>
  );
}
