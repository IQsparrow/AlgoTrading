import { useEffect, useState } from "react";
import { getDeploymentSignals } from "../api/paper";
import { errorMessage } from "../api/client";
import type { PaperAccountView, PaperDeployment, PaperLedgerRow, PaperOrder, PaperRiskEvent, PaperSignal } from "../api/types";
import { describeInstrument } from "../lib/paper";
import { formatAsOf } from "../lib/market";
import { LIVE_POLL_MS } from "../lib/live";
import { DataTable } from "./ui/DataTable";
import { Money, Delta } from "./ui/Money";
import { Tabs } from "./ui/Tabs";
import { EmptyState } from "./ui/EmptyState";
import { Button } from "./ui/Button";
import { enumLabel } from "../lib/format";

interface Props {
  view: PaperAccountView; orders: PaperOrder[]; ledger: PaperLedgerRow[]; risk: PaperRiskEvent[];
  selected?: PaperDeployment; busy: boolean; onDetails: (order: PaperOrder) => void;
}

export function DeploymentDetails({ view, orders, ledger, risk, selected, busy, onDetails }: Props) {
  const [tab, setTab] = useState("positions");
  const [signals, setSignals] = useState<PaperSignal[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  const id = selected?.id;
  const source = selected?.signal_source;
  const mode = selected?.mode;
  useEffect(() => {
    if (!id || source !== "external" || tab !== "signals") return;
    let active = true;
    setSignals([]); setLoading(true); setError("");
    const load = () => getDeploymentSignals(id).then((result) => {
      if (active) { setSignals(result.items); setError(""); }
    }).catch((err: unknown) => { if (active) setError(errorMessage(err)); })
      .finally(() => { if (active) setLoading(false); });
    void load();
    const timer = mode === "paper-live" ? window.setInterval(load, LIVE_POLL_MS) : null;
    return () => { active = false; if (timer !== null) window.clearInterval(timer); };
  }, [id, source, mode, tab, retry]);
  const visibleOrders = selected ? orders.filter((order) => order.deployment_id === selected.id) : orders;
  const orderIds = new Set(visibleOrders.map((order) => order.id));
  const visibleLedger = selected ? ledger.filter((entry) => entry.ref_order_id && orderIds.has(entry.ref_order_id)) : ledger;
  const visibleRisk = selected ? risk.filter((event) => !event.deployment_id || event.deployment_id === selected.id) : risk;
  const positions = selected ? view.positions.filter((position) => position.instrument_id === selected.instrument_id) : view.positions;
  return <section className="deployment-detail-section">
    <Tabs label="Deployment details" value={tab} onChange={setTab} items={[
      { id: "positions", label: "Positions" }, { id: "orders", label: "Orders" }, { id: "ledger", label: "Ledger" },
      { id: "risk", label: "Risk events" }, { id: "signals", label: "Signals" },
    ]} />
    <p className="ui-field-hint">{selected ? `Selected deployment: ${describeInstrument(selected.instrument, "Instrument unavailable")}. Positions are account totals for this instrument.` : "All account activity."}</p>
    <div role="tabpanel">
      {tab === "positions" && <DataTable label="Open positions" rows={positions} rowKey={(row) => row.instrument_id} stickyFirst emptyMessage="No open positions." columns={[
        { key: "instrument", label: "Instrument", render: (row) => describeInstrument(row.instrument, "Instrument unavailable") },
        { key: "quantity", label: "Qty", numeric: true, render: (row) => row.net_qty },
        { key: "average", label: "Avg price", numeric: true, render: (row) => <Money value={row.avg_price} /> },
        { key: "mark", label: "Mark", numeric: true, render: (row) => <Money value={row.mark_price} /> },
        { key: "value", label: "Market value", numeric: true, render: (row) => <Money value={row.market_value} /> },
        { key: "margin", label: "Blocked margin", numeric: true, render: (row) => <Money value={row.blocked_margin} /> },
        { key: "unrealized", label: "Unrealized", numeric: true, render: (row) => <Delta value={row.unrealized_pnl} /> },
        { key: "realized", label: "Realized", numeric: true, render: (row) => <Delta value={row.realized_pnl} /> },
      ]} />}
      {tab === "orders" && <DataTable label="Orders" rows={visibleOrders} rowKey={(row) => row.id} stickyFirst emptyMessage="No orders yet." columns={[
        { key: "instrument", label: "Instrument", render: (row) => describeInstrument(row.instrument, "Instrument unavailable") },
        { key: "time", label: "Decided IST", render: (row) => row.decided_ts ? formatAsOf(row.decided_ts) : "--" },
        { key: "side", label: "Side", render: (row) => row.side },
        { key: "qty", label: "Qty", numeric: true, render: (row) => row.qty },
        { key: "price", label: "Ref price", numeric: true, render: (row) => row.ref_price ? <Money value={row.ref_price} /> : "--" },
        { key: "status", label: "Status", render: (row) => enumLabel(row.status) },
        { key: "reason", label: "Reason", render: (row) => row.reason },
        { key: "details", label: "Details", render: (row) => <Button variant="ghost" disabled={busy} onClick={() => onDetails(row)}>Details</Button> },
      ]} />}
      {tab === "ledger" && <DataTable label="Cash ledger" rows={visibleLedger} rowKey={(row) => String(row.seq)} emptyMessage="No ledger entries." columns={[
        { key: "type", label: "Type", render: (row) => enumLabel(row.entry_type) },
        { key: "time", label: "Time IST", render: (row) => row.ts_utc ? formatAsOf(row.ts_utc) : "--" },
        { key: "amount", label: "Amount", numeric: true, render: (row) => <Delta value={row.amount} /> },
        { key: "balance", label: "Balance", numeric: true, render: (row) => <Money value={row.balance_after} /> },
      ]} />}
      {tab === "risk" && <DataTable label="Risk events" rows={visibleRisk} rowKey={(row) => String(row.seq)} emptyMessage="No risk events." columns={[
        { key: "time", label: "Time IST", render: (row) => row.ts_utc ? formatAsOf(row.ts_utc) : "--" },
        { key: "rule", label: "Rule", render: (row) => enumLabel(row.rule) },
        { key: "decision", label: "Decision", render: (row) => enumLabel(row.decision) },
        { key: "reason", label: "Reason", render: (row) => row.reason },
      ]} />}
      {tab === "signals" && (source !== "external" ? <EmptyState message={selected ? "This deployment uses strategy rules." : "Select an outside-signal deployment to view its signals."} />
        : <DataTable label="Outside signals" rows={signals} rowKey={(row) => row.id} loading={loading} error={error || undefined}
          onRetry={() => setRetry((value) => value + 1)} emptyMessage="No outside signals received." columns={[
            { key: "time", label: "Received IST", render: (row) => formatAsOf(row.received_at) },
            { key: "source", label: "Source", render: (row) => enumLabel(row.source) },
            { key: "action", label: "Action", render: (row) => enumLabel(row.action) },
            { key: "status", label: "Status", render: (row) => enumLabel(row.status) },
            { key: "reason", label: "Reason", render: (row) => row.status_reason },
            { key: "bar", label: "Bar IST", render: (row) => row.bar_ts ? formatAsOf(row.bar_ts) : "--" },
            { key: "note", label: "Note", render: (row) => row.note },
          ]} />)}
    </div>
  </section>;
}