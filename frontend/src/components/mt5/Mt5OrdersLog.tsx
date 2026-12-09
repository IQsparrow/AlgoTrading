import { useState } from "react";
import type { Mt5OrderRecord, Mt5OrderStatus } from "../../api/mt5";
import { istUtcTextIso } from "../../lib/mt5Market";
import { actionText, messageText, trim } from "../../lib/mt5Orders";
import { Badge } from "../ui/Badge";
import { DataTable, type TableColumn } from "../ui/DataTable";
import { SelectField } from "../ui/SelectField";
import { IN_FLIGHT, type OrdersLog } from "./useMt5Orders";

const STATUS_TEXT: Record<Mt5OrderStatus, string> = {
  queued: "Queued: waiting for the bridge",
  sent: "Sent: waiting for the broker's answer",
  done: "Done",
  rejected: "Rejected",
  expired: "Expired: not carried out",
  cancelled: "Cancelled: not carried out",
  unknown: "Unknown: no answer yet; the app is checking the terminal",
};

function tone(status: Mt5OrderStatus): "up" | "down" | "neutral" {
  return status === "done" ? "up" : status === "queued" || status === "sent" || status === "unknown" ? "neutral" : "down";
}

/** One order's current state, as a line: status first, then the message, then how long it took. */
export function OrderStatusLine({ order }: { order: Mt5OrderRecord }) {
  const final = !IN_FLIGHT.includes(order.status);
  return (
    <div className="mt5-order-status" role="status" aria-live="polite" data-status={order.status}>
      <span className={`ui-value-${tone(order.status)}`}><strong>{STATUS_TEXT[order.status]}</strong></span>{" "}
      <span>{actionText(order)} {order.symbol}</span>
      {messageText(order) !== "" && <p className="ui-field-hint">{messageText(order)}</p>}
      {final && order.took_ms !== null && <p className="ui-field-hint">{order.took_ms} ms from the click to the result.</p>}
    </div>
  );
}

const FILTERS: { value: string; label: string }[] = [
  { value: "", label: "All statuses" },
  ...(["queued", "sent", "done", "rejected", "expired", "cancelled", "unknown"] as Mt5OrderStatus[]).map((s) => ({ value: s, label: s })),
];

/** The app's orders with the broker's message and every check that ran. Read-only: rows never change after they finish. */
export function Mt5OrdersLog({ log }: { log: OrdersLog }) {
  const [status, setStatus] = useState("");
  const rows = (log.items ?? []).filter((o) => status === "" || o.status === status);
  const columns: TableColumn<Mt5OrderRecord>[] = [
    {
      key: "time", label: "Time", render: (o) => {
        const t = istUtcTextIso(o.created_at);
        return <time dateTime={o.created_at} title={t.utc}>{t.ist}</time>;
      },
    },
    { key: "action", label: "Order", render: (o) => `${actionText(o)} ${o.symbol}` },
    { key: "volume", label: "Lots", numeric: true, render: (o) => (o.volume === null ? "--" : trim(o.volume)) },
    { key: "price", label: "Price", numeric: true, render: (o) => o.price ?? "--" },
    { key: "sl", optional: true, label: "SL", numeric: true, render: (o) => (o.sl === null || Number(o.sl) === 0 ? "--" : o.sl) },
    { key: "tp", optional: true, label: "TP", numeric: true, render: (o) => (o.tp === null || Number(o.tp) === 0 ? "--" : o.tp) },
    { key: "status", label: "Status", render: (o) => <Badge variant={o.status === "done" ? "reviewed" : o.status === "rejected" ? "review" : "status"}>{o.status}</Badge> },
    {
      key: "message", label: "Message", render: (o) => (
        <details className="mt5-checks">
          <summary>{messageText(o) || "--"}{o.took_ms !== null ? ` · ${o.took_ms} ms` : ""}</summary>
          <ul aria-label={`Checks for order ${o.comment}`}>
            {o.checks.map((c) => (
              <li key={c.name} className={c.ok ? "ui-value-up" : "ui-value-down"}><strong>{c.ok ? "passed" : "FAILED"}</strong> {c.name}: {c.detail}</li>
            ))}
          </ul>
          <p className="ui-field-hint">Tag {o.comment}{o.result.order_ticket ? ` · order ${o.result.order_ticket}` : ""}{o.result.deal_ticket ? ` · deal ${o.result.deal_ticket}` : ""}</p>
        </details>
      ),
    },
  ];
  return (
    <section className="ui-card mt5-orders-log" aria-label="Orders log">
      <h3>Orders log <span className="ui-field-hint">{log.total.toLocaleString("en-US")} in all</span></h3>
      <div className="mt5-range">
        <SelectField label="Status" value={status} onValueChange={setStatus} options={FILTERS} />
      </div>
      <DataTable label="Orders" dense rows={rows} loading={log.items === null && log.error === ""} error={log.error} onRetry={() => void log.reload()}
        rowKey={(o) => o.id} columns={columns} emptyMessage="No orders yet. Orders placed from the ticket appear here." />
    </section>
  );
}
