import { useEffect, useState } from "react";
import { Plus, RefreshCw, Pause, Play } from "lucide-react";
import { apiRequest, errorMessage } from "../api/client";
import {
  createAccount, createDeployment, getAccount, getLedger, getOrderDetail, getOrders, getReconciliation,
  getRiskEvents, listAccounts, listDeployments, setDeploymentEnabled, stepDeployment,
} from "../api/paper";
import { listStrategies, listVersions } from "../api/strategies";
import { backtestOnlyFeatures, refusalMessage } from "../lib/legs";
import type { LiveStatus } from "../api/connections";
import type { RatesMeta } from "../api/rates";
import type { Instrument, PaperAccount, PaperAccountView, PaperDeployment, PaperLedgerRow, PaperOrder,
  PaperOrderDetail, PaperRiskEvent, PaperStepResult, ReconcileReport } from "../api/types";
import { LIVE_MODE, LIVE_POLL_MS, canManuallyStep, feedLag } from "../lib/live";
import { formatAsOf, instrumentsUrl } from "../lib/market";
import { formatMoney } from "../lib/format";
import { describeInstrument, reconcileLabel, stepSummary, validateCapital } from "../lib/paper";
import { DUPLICATE_DEPLOYMENT_TEXT, dayRealized, deploymentPayload, duplicateDeploymentId, istDay, signalSourceLabel } from "../lib/deployments";
import { InstrumentPicker } from "./InstrumentPicker";
import { DeploymentDetails } from "./DeploymentDetails";
import { SessionNotice } from "./SessionNotice";
import { Badge } from "./ui/Badge";
import { Banner } from "./ui/Banner";
import { Button } from "./ui/Button";
import { ConfirmDialog } from "./ui/ConfirmDialog";
import { DataTable } from "./ui/DataTable";
import { Drawer } from "./ui/Drawer";
import { EmptyState } from "./ui/EmptyState";
import { FormField } from "./ui/FormField";
import { KpiCard } from "./ui/KpiCard";
import { Money, Delta } from "./ui/Money";
import { StatusPill } from "./ui/StatusPill";
import { Toast } from "./ui/Toast";
import { HelpTip } from "./ui/HelpTip";
import { InlineNote } from "./ui/InlineNote";
import { StepForm, StepSummary } from "./ui/StepForm";
import { forSide } from "../lib/strategyMarket";

interface VersionOption { id: string; label: string; backtestOnly: boolean }
interface AccountData {
  view: PaperAccountView; recon: ReconcileReport; deployments: PaperDeployment[];
  orders: PaperOrder[]; ledger: PaperLedgerRow[]; risk: PaperRiskEvent[];
}
interface Props { role?: string | null; feed?: LiveStatus | null; rates?: RatesMeta | null; onOpenRisk?: () => void }
interface Confirmation { title: string; text: string; action: () => Promise<string | void> }

async function loadAccount(id: string): Promise<AccountData> {
  const [view, recon, deployments, orders, ledger, risk] = await Promise.all([
    getAccount(id), getReconciliation(id), listDeployments(id), getOrders(id), getLedger(id), getRiskEvents(id),
  ]);
  return { view, recon, deployments, orders, ledger, risk };
}

export function PaperPanel({ role = null, feed = null, rates = null, onOpenRisk }: Props) {
  const [accounts, setAccounts] = useState<PaperAccount[]>([]);
  const [accountId, setAccountId] = useState("");
  const [data, setData] = useState<AccountData | null>(null);
  const [instrument, setInstrument] = useState<Instrument | null>(null);
  const [instruments, setInstruments] = useState<Instrument[]>([]);
  const [versions, setVersions] = useState<VersionOption[]>([]);
  const [selectedId, setSelectedId] = useState("");
  const [stepResults, setStepResults] = useState<Record<string, PaperStepResult>>({});
  const [detail, setDetail] = useState<PaperOrderDetail | null>(null);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [actionError, setActionError] = useState("");
  const [duplicateId, setDuplicateId] = useState("");
  const [notice, setNotice] = useState("");
  const [retry, setRetry] = useState(0);
  const [drawer, setDrawer] = useState<"account" | "deployment" | null>(null);
  const [confirmation, setConfirmation] = useState<Confirmation | null>(null);
  const [newName, setNewName] = useState("");
  const [newCapital, setNewCapital] = useState("100000");
  const [depVersionId, setDepVersionId] = useState("");
  const [depDate, setDepDate] = useState("");
  const [depSlippage, setDepSlippage] = useState("5");
  const [depMode, setDepMode] = useState<"paper" | "paper-live">("paper");
  const [signalSource, setSignalSource] = useState<"rules" | "external">("rules");
  const [contractMode, setContractMode] = useState("specific");
  const [lots, setLots] = useState("");

  useEffect(() => {
    let active = true;
    setLoading(true); setLoadError("");
    Promise.all([listAccounts(), apiRequest<Instrument[]>(instrumentsUrl("", "ALL")),
      listStrategies().then((list) => Promise.all(forSide(list, "india").map(async (strategy) => ({ strategy, versions: await listVersions(strategy.id) })))),
    ]).then(([nextAccounts, nextInstruments, groups]) => {
      if (!active) return;
      setAccounts(nextAccounts); setInstruments(nextInstruments);
      setAccountId((current) => current || nextAccounts[0]?.id || "");
      setInstrument((current) => current ?? nextInstruments.find((item) => item.symbol.toUpperCase() === "NIFTY 50") ?? nextInstruments[0] ?? null);
      const options = groups.flatMap((group) => group.versions.map((version) => ({ id: version.id, label: `${group.strategy.name} v${version.version_int}`, backtestOnly: backtestOnlyFeatures(version.dsl_json).length > 0 })));
      setVersions(options); setDepVersionId((current) => current || options.find((o) => !o.backtestOnly)?.id || "");
    }).catch((error: unknown) => { if (active) setLoadError(errorMessage(error)); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [retry]);

  useEffect(() => {
    setData(null); setStepResults({}); setDetail(null); setSelectedId("");
    if (!accountId) return;
    let active = true;
    setLoading(true); setLoadError("");
    loadAccount(accountId).then((next) => { if (active) setData(next); })
      .catch((error: unknown) => { if (active) setLoadError(errorMessage(error)); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [accountId, retry]);

  const hasLive = data?.deployments.some((deployment) => deployment.mode === LIVE_MODE) ?? false;
  useEffect(() => {
    if (!accountId || !hasLive) return;
    let active = true;
    const timer = window.setInterval(() => {
      loadAccount(accountId).then((next) => { if (active) setData(next); }).catch(() => undefined);
    }, LIVE_POLL_MS);
    return () => { active = false; window.clearInterval(timer); };
  }, [accountId, hasLive]);

  async function runAction(task: () => Promise<string | void>) {
    setBusy(true); setActionError(""); setDuplicateId(""); setNotice("");
    try { const message = await task(); if (message) setNotice(message); }
    catch (error) {
      const existing = duplicateDeploymentId(error);
      if (existing) { setDuplicateId(existing); setActionError(DUPLICATE_DEPLOYMENT_TEXT); } else setActionError(refusalMessage(error));
    }
    finally {
      if (accountId) {
        try { setData(await loadAccount(accountId)); }
        catch (error) { setActionError(refusalMessage(error)); }
      }
      setBusy(false);
    }
  }

  const showExisting = duplicateId && data?.deployments.some((d) => d.id === duplicateId)
    ? { label: "Show that deployment", onClick: () => { setSelectedId(duplicateId); setDrawer(null); setActionError(""); setDuplicateId(""); } }
    : undefined;

  async function onCreateAccount() {
    const error = validateCapital(newCapital);
    if (!newName.trim() || error) { setActionError(error ?? "Name the account."); return; }
    setBusy(true); setActionError("");
    try {
      const account = await createAccount(newName.trim(), newCapital.trim());
      setAccounts((current) => [...current, account]); setAccountId(account.id); setNewName("");
      setDrawer(null); setNotice(`Created account ${account.name}`);
    } catch (failure) { setActionError(refusalMessage(failure)); }
    finally { setBusy(false); }
  }

  function onDeploy() {
    const payload = deploymentPayload({ accountId, versionId: depVersionId, instrumentId: instrument?.id ?? "",
      date: depDate, slippage: depSlippage, contractMode, mode: depMode, lots, signalSource });
    if (!payload.ok) { setActionError(payload.error); return; }
    void runAction(async () => {
      const created = await createDeployment(payload.value); setSelectedId(created.id); setDrawer(null);
      return depMode === LIVE_MODE ? "Live-paper deployment created. The feed runner processes its bars." : "Deployment created. Step it to process bars.";
    });
  }

  const onStep = (deployment: PaperDeployment) => runAction(async () => {
    const result = await stepDeployment(deployment.id);
    setStepResults((current) => ({ ...current, [deployment.id]: result })); return stepSummary(result);
  });
  async function onDetails(order: PaperOrder) {
    setBusy(true); setActionError("");
    try { setDetail(await getOrderDetail(order.id)); }
    catch (error) { setActionError(refusalMessage(error)); }
    finally { setBusy(false); }
  }
  const selected = data?.deployments.find((deployment) => deployment.id === selectedId);
  const today = istDay(new Date());
  const dayPnl = data ? dayRealized(data.deployments, today) : null;
  const suggested = versions.find((version) => version.label.includes("Manual and outside signals"));
  const versionLabel = (id: string) => versions.find((version) => version.id === id)?.label ?? "Version unavailable";
  const openDrawer = (next: "account" | "deployment") => { setActionError(""); setDrawer(next); };

  return <div className="deployments-page">
    <div className="deployment-page-head">
      <div><div className="ui-heading-row"><h2>Deployments</h2><HelpTip label="Deployments">Paper accounts, running strategies and risk-checked fills.</HelpTip></div></div>
      <div className="deployment-actions"><Button onClick={() => openDrawer("account")} disabled={busy}><Plus size={16} aria-hidden="true" /> Account</Button>
        <Button variant="primary" onClick={() => openDrawer("deployment")} disabled={busy || !accountId}><Plus size={16} aria-hidden="true" /> New deployment</Button></div>
    </div>
    <label className="deployment-select">Account<select aria-label="Paper account" value={accountId} disabled={busy || accounts.length === 0}
      onChange={(event) => setAccountId(event.target.value)}>
      {accounts.length === 0 && <option value="">No accounts</option>}
      {accounts.map((account) => <option key={account.id} value={account.id}>{account.name}</option>)}
    </select></label>
    {loadError && <Banner tone="danger" text={loadError} action={{ label: "Retry", onClick: () => setRetry((value) => value + 1) }} />}
    {actionError && drawer === null && <Banner tone="danger" text={actionError} action={showExisting} />}
    {loading && <div className="ui-kpi-grid">{["Cash", "Equity", "Day P&L", "Open positions"].map((label) => <KpiCard key={label} label={label} value="--" context="Loading account" loading />)}</div>}
    {!loading && !loadError && !data && <EmptyState message="No paper accounts yet." action={{ label: "Create account", onClick: () => openDrawer("account") }} />}
    {data && <>
      <div className="ui-kpi-grid">
        <KpiCard label="Cash" value={<Money value={data.view.cash} />} context="available cash" />
        <KpiCard label="Equity" value={<Money value={data.view.equity} />} context="includes open positions at mark" />
        <KpiCard label="Day P&L" value={dayPnl === null ? "--" : <Delta value={dayPnl} />} context={`realized · ${today} IST`} />
        <KpiCard label="Open positions" value={String(data.view.positions.filter((position) => position.net_qty !== 0).length)} context="account positions" />
      </div>
      <div className="deployment-actions"><Badge variant={data.view.mode === LIVE_MODE ? "live-paper" : "paper"}>{data.view.mode === LIVE_MODE ? "LIVE PAPER" : "PAPER"}</Badge>
        <Button onClick={() => void runAction(async () => { const recon = await getReconciliation(accountId); return reconcileLabel(recon).text; })} busy={busy}><RefreshCw size={16} aria-hidden="true" /> Reconcile</Button>
      </div>
      {data.view.kill_switch && <Banner tone="danger" text="Account kill switch is on. New entries are blocked; exits still run." />}
      <section className="deployment-limits" aria-label="Risk limits in use">
        <h3>Risk limits in use</h3>
        <dl className="limit-facts">
          {([
            ["Max order qty", formatMoney(String(data.view.risk_profile.max_order_qty), 0)],
            ["Max notional", formatMoney(String(data.view.risk_profile.max_notional), 0)],
            ["Max open positions", String(data.view.risk_profile.max_open_positions)],
            ["Max loss per trade", data.view.risk_profile.max_trade_loss == null ? "No limit" : formatMoney(String(data.view.risk_profile.max_trade_loss), 0)],
            ["Max daily loss", data.view.risk_profile.max_daily_loss == null ? "No limit" : formatMoney(String(data.view.risk_profile.max_daily_loss), 0)],
            ["Account kill switch", data.view.kill_switch ? "ON" : "Off"],
          ] as const).map(([label, value]) => (
            <div key={label}><dt>{label}</dt><dd className="ui-number">{value}</dd></div>
          ))}
        </dl>
        {onOpenRisk && <Button variant="ghost" onClick={onOpenRisk}>Change in Settings &gt; Risk limits</Button>}
      </section>
      <details className="deployment-disclosure"><summary>{reconcileLabel(data.recon).text}</summary>
        <ul>{data.recon.checks.map((check) => <li key={check.name}>{check.ok ? "OK" : "Mismatch"}: {check.name} — {check.detail}</li>)}</ul>
        <p className="ui-field-hint">Cash in ledger <Money value={data.recon.cash.ledger} />; expected from executions <Money value={data.recon.cash.expected} />.</p>
      </details>
      {data.deployments.some((deployment) => deployment.mode === LIVE_MODE) && (
        <SessionNotice status={feed} detail="Live-paper deployments wait for live bars and resume by themselves after login." />
      )}
      <div className="deployment-card-list">
        {data.deployments.length === 0 && <EmptyState message="No deployments yet." action={{ label: "New deployment", onClick: () => openDrawer("deployment") }} />}
        {data.deployments.map((deployment) => {
          const live = deployment.mode === LIVE_MODE;
          const halted = live && Boolean(feed?.feed.stale || feed?.feed.state === "TOKEN_EXPIRED");
          const item = instruments.find((candidate) => candidate.id === deployment.instrument_id);
          return <article key={deployment.id} className={`deployment-card ${selectedId === deployment.id ? "selected" : ""}`}>
            <div className="deployment-card-head"><div><h3>{describeInstrument(deployment.instrument, item?.symbol ?? "Instrument unavailable")}</h3><p className="ui-field-hint">{versionLabel(deployment.strategy_version_id)}</p></div>
              <StatusPill state={!deployment.enabled ? "paused" : halted ? "halted" : "running"} /></div>
            <div className="deployment-actions"><Badge variant={live ? "live-paper" : "paper"}>{live ? "LIVE PAPER" : "PAPER"}</Badge>
              <Badge variant="status">{signalSourceLabel(deployment.signal_source)}</Badge>
              {item?.data_source && <Badge variant={item.data_source.toUpperCase() === "SYNTHETIC" ? "synthetic" : "real"}>{item.data_source}</Badge>}
              {deployment.cost_model_id === "in_fno_v1" && <Badge variant={rates?.status === "REVIEWED" ? "reviewed" : "review"}>{rates?.status === "REVIEWED" ? "REVIEWED" : "RATES TO REVIEW"}</Badge>}
            </div>
            <p className="ui-field-hint">Cursor <span className="ui-number">{deployment.cursor_ts ? formatAsOf(deployment.cursor_ts) : "not started"}</span> · {deployment.has_position ? "In position" : "Flat"}</p>
            {live && <p className="ui-field-hint">Feed: {feed ? feedLag(feed.feed.last_message_age_seconds ?? null) : "status unavailable"}</p>}
            {halted && <Banner tone="danger" text={feed?.feed.state === "TOKEN_EXPIRED" ? "Token expired. New entries are blocked." : "Feed halted. New entries are blocked."} />}
            {deployment.data_halt_ts && <Banner tone="warn" text={`Data quality halt recorded at ${formatAsOf(deployment.data_halt_ts)}.`} />}
            {deployment.cost_model_id === "in_fno_v1" && rates?.caveat && <p className="ui-field-hint">{rates.caveat}</p>}
            {stepResults[deployment.id] && <p role="status">{stepSummary(stepResults[deployment.id])}</p>}
            <div className="deployment-actions"><Button aria-pressed={selectedId === deployment.id} onClick={() => setSelectedId(deployment.id)}>Details</Button>
              <Button onClick={() => void onStep(deployment)} disabled={busy || !deployment.enabled || !canManuallyStep(deployment.mode)} title={live ? "Live-paper bars are processed by the feed runner" : undefined}>Step</Button>
              <Button disabled={busy} onClick={() => setConfirmation({ title: deployment.enabled ? "Pause deployment?" : "Resume deployment?",
                text: deployment.enabled ? "This deployment stops processing bars until resumed." : "This deployment resumes processing eligible bars through the risk engine.",
                action: async () => { await setDeploymentEnabled(deployment.id, !deployment.enabled); return deployment.enabled ? "Deployment paused." : "Deployment resumed."; },
              })}>{deployment.enabled ? <Pause size={16} aria-hidden="true" /> : <Play size={16} aria-hidden="true" />}{deployment.enabled ? "Pause" : "Resume"}</Button>
            </div>
          </article>;
        })}
      </div>
      <label className="deployment-select">Activity<select aria-label="Selected deployment" value={selectedId} onChange={(event) => setSelectedId(event.target.value)}>
        <option value="">All account activity</option>{data.deployments.map((deployment) => <option key={deployment.id} value={deployment.id}>{describeInstrument(deployment.instrument, "Instrument unavailable")} · {versionLabel(deployment.strategy_version_id)} · {deployment.mode === LIVE_MODE ? "Live paper" : "Paper"} · {signalSourceLabel(deployment.signal_source)}</option>)}
      </select></label>
      <DeploymentDetails key={accountId} view={data.view} orders={data.orders} ledger={data.ledger} risk={data.risk} selected={selected} busy={busy} onDetails={(order) => void onDetails(order)} />
    </>}

    <Drawer open={drawer !== null} title={drawer === "account" ? "New paper account" : "New deployment"} onClose={() => { if (!busy) setDrawer(null); }}>
      {actionError && <Banner tone="danger" text={actionError} action={showExisting} />}
      {drawer === "account" ? <><FormField label="Account name" value={newName} onValueChange={setNewName} disabled={busy} />
        <FormField label="Account capital" value={newCapital} onValueChange={setNewCapital} disabled={busy} />
        <Button variant="primary" busy={busy} onClick={() => void onCreateAccount()}>Create account</Button></>
        : <StepForm label="New deployment" onCancel={() => setDrawer(null)} cancelDisabled={busy} steps={[
          { id: "what", label: "What to run", complete: depVersionId !== "" && instrument !== null, content: <>
            <label className="deployment-select">Account<select aria-label="Deployment account" value={accountId} disabled={busy} onChange={(event) => setAccountId(event.target.value)}>
              {accounts.map((account) => <option key={account.id} value={account.id}>{account.name}</option>)}
            </select></label>
            <label className="deployment-select">Strategy version<select aria-label="Strategy version" value={depVersionId} onChange={(event) => setDepVersionId(event.target.value)} disabled={busy || versions.length === 0}>
              {versions.length === 0 && <option value="">Save a strategy version first</option>}{versions.map((version) => <option key={version.id} value={version.id} disabled={version.backtestOnly}>{version.label}{version.backtestOnly ? " — backtest only" : ""}</option>)}
            </select></label>
            <InstrumentPicker selected={instrument} onSelect={setInstrument} disabled={busy} />
            <label className="deployment-select">Signals come from<select aria-label="Signals come from" value={signalSource} onChange={(event) => setSignalSource(event.target.value as "rules" | "external")} disabled={busy}>
              <option value="rules">Strategy rules</option><option value="external">Outside signals</option>
            </select></label>
            {signalSource === "external" && <><p className="ui-field-hint">The strategy's entry and exit rules are not used. Its timeframe, session, sizing, stop and target still apply, and every risk check still runs.</p>
              <p className="ui-field-hint">Suggested template: Manual and outside signals.</p>{suggested && <Button onClick={() => setDepVersionId(suggested.id)}>Use Manual and outside signals</Button>}</>}
          </> },
          { id: "how", label: "How it runs", complete: depDate !== "", content: <>
            <label className="deployment-select">Deployment mode<select aria-label="Deployment mode" value={depMode} onChange={(event) => setDepMode(event.target.value as "paper" | "paper-live")} disabled={busy}>
              <option value="paper">Paper</option><option value="paper-live" disabled={role !== "owner"}>Live paper{role !== "owner" ? " (Owner only)" : ""}</option>
            </select></label>
            <label className="deployment-select">Contract mode<select aria-label="Contract mode" value={contractMode} onChange={(event) => setContractMode(event.target.value)} disabled={busy}>
              <option value="specific">Specific</option><option value="continuous">Continuous</option>
            </select></label>
            <FormField label="Lots" value={lots} onValueChange={setLots} hint="Optional positive whole number" disabled={busy} />
            <FormField label="Start date" type="date" value={depDate} onValueChange={setDepDate} hint="IST, 09:15 session open" disabled={busy} />
            <FormField label="Deployment slippage bps" value={depSlippage} onValueChange={setDepSlippage} disabled={busy} />
          </> },
        ]} review={{ content: <>
          <StepSummary items={[
            { label: "Account", value: accounts.find((a) => a.id === accountId)?.name ?? "", missing: accountId === "" },
            { label: "Strategy version", value: versions.find((v) => v.id === depVersionId)?.label ?? "", missing: depVersionId === "" },
            { label: "Instrument", value: instrument?.symbol ?? "", missing: instrument === null },
            { label: "Signals come from", value: signalSource === "external" ? "Outside signals" : "Strategy rules" },
            { label: "Mode", value: depMode === LIVE_MODE ? "Live paper" : "Paper" },
            { label: "Contract mode", value: contractMode === "continuous" ? "Continuous" : "Specific" },
            { label: "Lots", value: lots.trim() || "From the strategy's sizing" },
            { label: "Start", value: depDate !== "" ? `${depDate}, 09:15 IST` : "", missing: depDate === "" },
            { label: "Slippage", value: `${depSlippage || "0"} bps` },
          ]} />
          {depMode === LIVE_MODE && <InlineNote text="Live market data, paper fills only. No real orders are placed." />}
          <div><Button variant="primary" busy={busy} onClick={onDeploy}>Deploy strategy</Button></div>
        </> }} />}
    </Drawer>
    <Drawer open={detail !== null} title="Order details" onClose={() => setDetail(null)}>
      {detail && <><p>{detail.side} {detail.qty} {describeInstrument(detail.instrument, "Instrument unavailable")} · {detail.status}</p>
        <DataTable label="Order events" rows={detail.events} rowKey={(event) => String(event.seq)} columns={[
          { key: "event", label: "Event", render: (event) => event.event_type }, { key: "time", label: "Time IST", render: (event) => event.ts_utc ? formatAsOf(event.ts_utc) : "--" },
          { key: "payload", label: "Payload", render: (event) => event.payload ? JSON.stringify(event.payload) : "" },
        ]} /><DataTable label="Executions" rows={detail.executions} rowKey={(execution) => String(execution.seq)} columns={[
          { key: "side", label: "Side", render: (execution) => execution.side }, { key: "qty", label: "Qty", numeric: true, render: (execution) => execution.qty },
          { key: "price", label: "Price", numeric: true, render: (execution) => <Money value={execution.price} /> }, { key: "fee", label: "Fee", numeric: true, render: (execution) => <Money value={execution.fee} /> },
        ]} /></>}
    </Drawer>
    <ConfirmDialog open={confirmation !== null} title={confirmation?.title ?? "Confirm"} consequence={confirmation?.text ?? ""} busy={busy}
      onClose={() => setConfirmation(null)} onConfirm={() => { if (confirmation) void runAction(async () => { const message = await confirmation.action(); setConfirmation(null); return message; }); }} />
    {notice && <Toast message={notice} onDismiss={() => setNotice("")} />}
    {actionError && confirmation && <Toast tone="error" message={actionError} onDismiss={() => setActionError("")} />}
  </div>;
}