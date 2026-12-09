import type { PaperOrder, PaperPosition } from "../api/types";
import { enumLabel } from "../lib/format";
import { formatAsOf } from "../lib/market";
import { describeInstrument } from "../lib/paper";
import { Button } from "./ui/Button";
import { DataTable } from "./ui/DataTable";
import { Delta, Money } from "./ui/Money";

/** Open positions of a paper account (one row per instrument). */
export function PaperPositionsTable({ rows, loading = false, emptyMessage = "No open positions." }: { rows: PaperPosition[]; loading?: boolean; emptyMessage?: string }) {
  return <DataTable label="Open positions" rows={rows} rowKey={(row) => row.instrument_id} stickyFirst loading={loading} emptyMessage={emptyMessage} columns={[
    { key: "instrument", label: "Instrument", render: (row) => describeInstrument(row.instrument, "Instrument unavailable") },
    { key: "quantity", label: "Qty", numeric: true, render: (row) => row.net_qty },
    { key: "average", label: "Avg price", numeric: true, render: (row) => <Money value={row.avg_price} /> },
    { key: "mark", label: "Mark", numeric: true, render: (row) => <Money value={row.mark_price} /> },
    { key: "value", optional: true, label: "Market value", numeric: true, render: (row) => <Money value={row.market_value} /> },
    { key: "margin", optional: true, label: "Blocked margin", numeric: true, render: (row) => <Money value={row.blocked_margin} /> },
    { key: "unrealized", label: "Unrealized", numeric: true, render: (row) => <Delta value={row.unrealized_pnl} /> },
    { key: "realized", label: "Realized", numeric: true, render: (row) => <Delta value={row.realized_pnl} /> },
  ]} />;
}

/** Orders of a paper account, newest as the server lists them. `onDetails` adds a Details button. */
export function PaperOrdersTable({ rows, loading = false, busy = false, onDetails }: { rows: PaperOrder[]; loading?: boolean; busy?: boolean; onDetails?: (order: PaperOrder) => void }) {
  return <DataTable label="Orders" rows={rows} rowKey={(row) => row.id} stickyFirst loading={loading} emptyMessage="No orders yet." columns={[
    { key: "instrument", label: "Instrument", render: (row) => describeInstrument(row.instrument, "Instrument unavailable") },
    { key: "time", label: "Decided IST", render: (row) => row.decided_ts ? formatAsOf(row.decided_ts) : "--" },
    { key: "side", label: "Side", render: (row) => row.side },
    { key: "qty", label: "Qty", numeric: true, render: (row) => row.qty },
    { key: "price", label: "Ref price", numeric: true, render: (row) => row.ref_price ? <Money value={row.ref_price} /> : "--" },
    { key: "status", label: "Status", render: (row) => enumLabel(row.status) },
    { key: "reason", optional: true, label: "Reason", render: (row) => row.reason },
    ...(onDetails ? [{ key: "details", pinned: true, label: "Details", render: (row: PaperOrder) => <Button variant="ghost" disabled={busy} onClick={() => onDetails(row)}>Details</Button> }] : []),
  ]} />;
}
