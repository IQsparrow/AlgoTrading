import { useEffect, useState } from "react";
import { Plus } from "lucide-react";
import { formatIstDate, formatIstTime, formatPercent } from "../../lib/format";
import { Badge, type BadgeVariant } from "./Badge";
import { Banner } from "./Banner";
import { Button, type ButtonVariant } from "./Button";
import { ConfirmDialog } from "./ConfirmDialog";
import { DataTable, type TableColumn } from "./DataTable";
import { Drawer } from "./Drawer";
import { EmptyState } from "./EmptyState";
import { FormField } from "./FormField";
import { KpiCard } from "./KpiCard";
import { Delta, Money } from "./Money";
import { StatusPill } from "./StatusPill";
import { Tabs } from "./Tabs";
import { Toast } from "./Toast";

const badges: BadgeVariant[] = ["paper", "live-paper", "synthetic", "real", "review", "reviewed", "ai", "owner", "status"];
const buttons: ButtonVariant[] = ["primary", "secondary", "ghost", "danger", "ai"];
const quotes = Array.from({ length: 12 }, (_, index) => ({
  symbol: `NIFTY 28 NOV ${24000 + index * 50} CE`, price: "1234.50", delta: "-0.532", iv: "0.1845", source: "SYNTHETIC",
}));
const columns: TableColumn<(typeof quotes)[number]>[] = [
  { key: "symbol", label: "Contract", render: (row) => row.symbol },
  { key: "price", label: "Premium", numeric: true, render: (row) => <Money value={row.price} /> },
  { key: "delta", label: "Delta", numeric: true, render: (row) => <Delta value={row.delta} places={3} /> },
  { key: "iv", label: "IV assumed", numeric: true, render: (row) => formatPercent(row.iv) },
  { key: "source", label: "Source", render: () => <Badge variant="synthetic">SYNTHETIC</Badge> },
];

export default function UiPreview() {
  const [drawer, setDrawer] = useState(false);
  const [confirm, setConfirm] = useState<"danger" | "normal" | "busy" | null>(null);
  const [tab, setTab] = useState("positions");
  const [notice, setNotice] = useState<{ message: string; tone: "success" | "info" | "error" } | null>(null);
  const [retry, setRetry] = useState(false);
  const [bannerHidden, setBannerHidden] = useState(false);
  useEffect(() => {
    if (confirm !== "busy") return;
    const timer = window.setTimeout(() => setConfirm("normal"), 4000);
    return () => window.clearTimeout(timer);
  }, [confirm]);
  const inform = () => setNotice({ message: "Preview action completed.", tone: "success" });
  return <main className="ui-preview">
    <header className="ui-preview-header"><p className="caption">Midnight · Component catalog</p>
      <h1>Shared components</h1><Badge variant="paper">PAPER</Badge></header>

    <section aria-labelledby="preview-badges"><h2 id="preview-badges">Badges and status</h2>
      <div className="ui-preview-row">{badges.map((variant) => <Badge key={variant} variant={variant}>{variant}</Badge>)}</div>
      <div className="ui-preview-row">{(["running", "paused", "halted", "stopped"] as const).map((state) =>
        <StatusPill key={state} state={state} />)}</div>
      <div className="ui-preview-row">
        <StatusPill tone="grey">Not connected</StatusPill><StatusPill tone="green">Live · 1 s</StatusPill>
        <StatusPill tone="amber">Stale · 14 s</StatusPill><StatusPill tone="red">Token expired</StatusPill>
      </div>
    </section>

    <section aria-labelledby="preview-buttons"><h2 id="preview-buttons">Buttons</h2>
      {buttons.map((variant) => <div className="ui-preview-row" key={variant}>
        <Button variant={variant} onClick={inform}>{variant}</Button>
        <Button variant={variant} disabled>{variant} disabled</Button>
        <Button variant={variant} busy busyLabel={`${variant} working`}>{variant}</Button>
      </div>)}
      <Button onClick={inform} aria-label="Add item" title="Add item"><Plus size={18} aria-hidden="true" /></Button>
    </section>

    <section aria-labelledby="preview-numbers"><h2 id="preview-numbers">Money and KPIs</h2>
      <div className="ui-kpi-grid">
        <KpiCard label="Net P&L" value={<Delta value="1234.50" />} context="realized" />
        <KpiCard label="Open P&L" value={<Delta value="-234.50" />} context="includes open positions at mark" />
        <KpiCard label="Equity" value={<Money value="100000" />} context="at mark" loading />
        <KpiCard label="Costs" value={<Money value="0" />} context="rate set v1" error="Quote unavailable" />
      </div>
      <div className="ui-preview-row"><Money value="9007199254740993.11" /><Money value="-1234.50" />
        <Delta value="0" /><Delta value="bad" /><Money value="bad" />
        <span className="ui-number">{formatPercent("0.18")}</span>
        <span className="ui-number">{formatIstDate("2026-11-27T18:45:01Z")} · {formatIstTime("2026-11-27T18:45:01Z")} IST</span>
      </div>
    </section>

    <section aria-labelledby="preview-tables"><h2 id="preview-tables">Data tables</h2>
      <h3>Data · sticky contract column</h3>
      <DataTable label="Synthetic quotes" columns={columns} rows={quotes} rowKey={(row) => row.symbol} stickyFirst />
      <h3>Dense rows</h3>
      <DataTable label="Dense quotes" columns={columns} rows={quotes.slice(0, 2)} rowKey={(row) => row.symbol} dense />
      <h3>Loading</h3>
      <DataTable label="Loading quotes" columns={columns} rows={[]} rowKey={(row) => row.symbol} loading />
      <h3>Empty</h3>
      <DataTable label="Empty quotes" columns={columns} rows={[]} rowKey={(row) => row.symbol}
        emptyMessage="No contracts in this watchlist." emptyAction={{ label: "Add contract", onClick: inform }} />
      <h3>Error</h3>
      <DataTable label="Quote error" columns={columns} rows={retry ? quotes.slice(0, 1) : []} rowKey={(row) => row.symbol}
        error={retry ? undefined : "Quotes could not be loaded."} onRetry={() => setRetry(true)} />
    </section>

    <section aria-labelledby="preview-fields"><h2 id="preview-fields">Form fields</h2>
      <div className="ui-preview-fields">
        <FormField label="Account name" hint="A short name for this account." />
        <FormField label="Invalid name" error="Name is required." />
        <FormField label="Member setting" defaultValue="Read only" disabled hint="Owner only" />
        <FormField label="New API key" secret hint="Write-only key." />
        <FormField label="Saved API key" secret saved />
        <FormField label="Disabled API key" secret saved disabled hint="Owner only" />
      </div>
    </section>

    <section aria-labelledby="preview-banners"><h2 id="preview-banners">Banners and empty states</h2>
      <Banner tone="info" text="Stored results retain their original rates." />
      <Banner tone="warn" text="Rates to review." action={{ label: "Review", onClick: inform }} />
      {!bannerHidden && <Banner tone="danger" text="Feed halted: new entries are blocked."
        onDismiss={() => setBannerHidden(true)} />}
      <EmptyState message="No deployments in this account." action={{ label: "New deployment", onClick: inform }} />
      <EmptyState message="No risk events today." />
    </section>

    <section aria-labelledby="preview-overlays"><h2 id="preview-overlays">Tabs, dialogs, drawer and toasts</h2>
      <Tabs label="Preview detail" value={tab} onChange={setTab} items={[
        { id: "positions", label: "Positions" }, { id: "orders", label: "Orders" },
        { id: "risk", label: "Risk events" }, { id: "disabled", label: "Unavailable", disabled: true },
      ]} />
      <p className="ui-tab-content" role="tabpanel">{tab === "positions" ? "No open positions." : tab === "orders" ? "No orders today." : "No risk events today."}</p>
      <div className="ui-preview-row">
        <Button onClick={() => setConfirm("danger")}>Open delete confirmation</Button>
        <Button onClick={() => setConfirm("normal")}>Open confirmation</Button>
        <Button onClick={() => setConfirm("busy")}>Open busy confirmation</Button>
        <Button onClick={() => setDrawer(true)}>Open drawer</Button>
      </div>
      <div className="ui-preview-row">{(["success", "info", "error"] as const).map((tone) =>
        <Button key={tone} onClick={() => setNotice({ tone, message: `${tone}: preview notification.` })}>
          Show {tone} toast</Button>)}</div>
    </section>

    <ConfirmDialog open={confirm !== null} title={confirm === "danger" ? "Delete draft?" : "Save settings?"}
      consequence="This preview changes no stored data." confirmLabel={confirm === "danger" ? "Delete" : "Save"}
      destructive={confirm === "danger"} busy={confirm === "busy"} onClose={() => setConfirm(null)}
      onConfirm={() => { setConfirm(null); inform(); }} />
    <Drawer open={drawer} title="New deployment" onClose={() => setDrawer(false)}>
      <Badge variant="paper">PAPER</Badge><FormField label="Deployment label" hint="Local preview only." />
      <FormField label="Broker key" secret saved />
      <Button variant="primary" onClick={() => { setDrawer(false); inform(); }}>Save preview</Button>
    </Drawer>
    {notice && <Toast key={`${notice.tone}-${notice.message}`} tone={notice.tone} message={notice.message} onDismiss={() => setNotice(null)} />}
  </main>;
}