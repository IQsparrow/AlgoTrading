import { useCallback, useEffect, useMemo, useState } from "react";
import { errorMessage } from "../../api/client";
import { getMt5Deals, listMt5Connections, type Mt5Connection, type Mt5Deal, type Mt5Deployment } from "../../api/mt5";
import { lastConnectionKey } from "../../lib/mt5Chart";
import { moneyTone, signedMoney } from "../../lib/mt5Bots";
import { formatMoney } from "../../lib/format";
import { Banner } from "../ui/Banner";
import { DataTable, type TableColumn } from "../ui/DataTable";
import { EmptyState } from "../ui/EmptyState";
import { SelectField } from "../ui/SelectField";
import { Mt5OrdersLog } from "./Mt5OrdersLog";
import { useMt5Deployments } from "./useMt5Bots";
import { useMt5OrdersLog } from "./useMt5Orders";

export type ActivityTab = "orders" | "deals" | "results";

function dealTime(msec: number): string {
  return new Date(msec).toISOString().replace("T", " ").slice(0, 19);
}

const DEAL_COLUMNS: TableColumn<Mt5Deal>[] = [
  { key: "time", label: "Time (UTC)", render: (d) => dealTime(d.time_msc) },
  { key: "symbol", label: "Symbol", render: (d) => d.symbol },
  { key: "type", label: "Type", render: (d) => `${d.type} ${d.entry}` },
  { key: "volume", label: "Lots", numeric: true, render: (d) => d.volume },
  { key: "price", label: "Price", numeric: true, render: (d) => d.price },
  { key: "profit", label: "Profit", numeric: true, render: (d) => <span className={`ui-value-${moneyTone(d.profit)}`}>{formatMoney(d.profit)}</span> },
];

function Deals({ id }: { id: string }) {
  const [items, setItems] = useState<Mt5Deal[] | null>(null);
  const [error, setError] = useState("");
  const load = useCallback(() => {
    getMt5Deals(id, { limit: 50, offset: 0 })
      .then((page) => {
        setItems(page.items);
        setError("");
      })
      .catch((err: unknown) => setError(errorMessage(err)));
  }, [id]);
  useEffect(() => {
    setItems(null);
    load();
  }, [load]);
  return (
    <section className="ui-card mt5-orders-log" aria-label="Deals">
      <h3>Deals</h3>
      <DataTable label="Deals" columns={DEAL_COLUMNS} rows={items ?? []} rowKey={(d) => String(d.ticket)} dense
        loading={items === null && error === ""} error={error !== "" && items === null ? error : undefined} onRetry={load}
        emptyMessage="No deals yet on this account." />
    </section>
  );
}

function Results({ id, currency }: { id: string; currency: string }) {
  const bots = useMt5Deployments(id, true);
  const columns: TableColumn<Mt5Deployment>[] = [
    { key: "bot", label: "Bot", render: (b) => <strong>{b.label || b.strategy_name || "Strategy"}</strong> },
    { key: "symbol", label: "Symbol", render: (b) => `${b.symbol} ${b.timeframe}` },
    { key: "today", label: `Today (${currency})`, numeric: true, render: (b) => <span className={`ui-value-${moneyTone(b.today)}`}>{signedMoney(b.today, "")}</span> },
  ];
  return (
    <section className="ui-card mt5-orders-log" aria-label="Bot results">
      <h3>Bot results</h3>
      <DataTable label="Bot results" columns={columns} rows={bots.items ?? []} rowKey={(b) => b.id} dense
        loading={bots.items === null && bots.error === ""} error={bots.error !== "" && bots.items === null ? bots.error : undefined}
        onRetry={() => void bots.reload()} emptyMessage="No bots yet. Create one in Automation." />
      <p className="ui-field-hint">Open a bot in Automation for its decisions, orders and every trade.</p>
    </section>
  );
}

/** Forex > Activity: the app's order log, the account's deals and what each bot made today. */
export function Mt5ActivityScreen({ userId, tab }: { userId: string | null; tab: ActivityTab }) {
  const user = userId ?? "anonymous";
  const [connections, setConnections] = useState<Mt5Connection[] | null>(null);
  const [error, setError] = useState("");
  const [chosen, setChosen] = useState(() => window.localStorage.getItem(lastConnectionKey(user)) ?? "");
  const load = useCallback(() => {
    listMt5Connections()
      .then((next) => {
        setConnections(next.items);
        setError("");
      })
      .catch((err: unknown) => setError(errorMessage(err)));
  }, []);
  useEffect(load, [load]);
  const connection = useMemo(() => connections?.find((c) => c.id === chosen) ?? connections?.[0] ?? null, [connections, chosen]);
  const log = useMt5OrdersLog(connection?.id ?? "", connection !== null && tab === "orders");

  if (connections === null) {
    return <section aria-label="Activity">{error !== "" ? <Banner tone="danger" text={error} action={{ label: "Retry", onClick: load }} /> : <p role="status">Loading connections...</p>}</section>;
  }
  if (connection === null) return <EmptyState message="No MT5 connection yet. Create one in Settings > Connections, attach the bridge, and come back." />;
  return (
    <section className="mt5-activity" aria-label="Forex activity">
      <SelectField label="Connection" value={connection.id}
        onValueChange={(id) => { setChosen(id); window.localStorage.setItem(lastConnectionKey(user), id); }}
        options={connections.map((c) => ({ value: c.id, label: c.label }))} />
      {tab === "orders" && <Mt5OrdersLog log={log} />}
      {tab === "deals" && <Deals id={connection.id} />}
      {tab === "results" && <Results id={connection.id} currency={connection.account?.currency ?? ""} />}
    </section>
  );
}