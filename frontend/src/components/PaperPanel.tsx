import { useEffect, useState } from "react";
import { apiRequest, errorMessage } from "../api/client";
import {
  createAccount,
  createDeployment,
  getAccount,
  getLedger,
  getOrderDetail,
  getOrders,
  getReconciliation,
  getRiskEvents,
  listAccounts,
  listDeployments,
  setDeploymentEnabled,
  setKillSwitch,
  stepDeployment,
  updateRiskProfile,
  type RiskProfileUpdate,
} from "../api/paper";
import { listStrategies, listVersions } from "../api/strategies";
import { RiskLimitsForm } from "./RiskLimitsForm";
import type {
  Instrument,
  PaperAccount,
  PaperAccountView,
  PaperDeployment,
  PaperLedgerRow,
  PaperOrder,
  PaperOrderDetail,
  PaperRiskEvent,
  PaperStepResult,
  ReconcileReport,
} from "../api/types";
import { InstrumentPicker } from "./InstrumentPicker";
import { AlertsPanel } from "./AlertsPanel";
import { LiveFeedPanel } from "./LiveFeedPanel";
import { ivNote } from "../lib/backtest";
import { LIVE_MODE, LIVE_POLL_MS, canManuallyStep, liveModeBadge } from "../lib/live";
import { formatAsOf, instrumentsUrl } from "../lib/market";
import {
  deploymentStatus,
  describeInstrument,
  pnlTone,
  reconcileLabel,
  sessionStartIso,
  stepSummary,
  validateCapital,
  validateSlippage,
} from "../lib/paper";

interface VersionOption {
  id: string;
  label: string;
}

interface AccountData {
  view: PaperAccountView;
  recon: ReconcileReport;
  deployments: PaperDeployment[];
  orders: PaperOrder[];
  ledger: PaperLedgerRow[];
  risk: PaperRiskEvent[];
}

const DEFAULT_CAPITAL = "100000";
const DEFAULT_SLIPPAGE = "5";

async function loadAccount(id: string): Promise<AccountData> {
  const [view, recon, deployments, orders, ledger, risk] = await Promise.all([
    getAccount(id),
    getReconciliation(id),
    listDeployments(id),
    getOrders(id),
    getLedger(id),
    getRiskEvents(id),
  ]);
  return { view, recon, deployments, orders, ledger, risk };
}

/** IST timestamp for a table cell; a missing value shows as a dash. */
function ist(value: string | null): string {
  return value === null ? "--" : formatAsOf(value);
}

function Card({ label, value, tone }: { label: string; value: string; tone?: "up" | "down" | "flat" }) {
  return (
    <div className="bt-card">
      <span className="bt-card-label">{label}</span>
      <span className={tone ? `bt-card-value paper-tone-${tone}` : "bt-card-value"}>{value}</span>
    </div>
  );
}

/** Paper trading (M6): accounts, kill switch, deployments with a manual step, orders, risk events, ledger, reconciliation. */
export function PaperPanel() {
  const [accounts, setAccounts] = useState<PaperAccount[]>([]);
  const [accountId, setAccountId] = useState("");
  const [data, setData] = useState<AccountData | null>(null);
  const [instrument, setInstrument] = useState<Instrument | null>(null);
  const [contractMode, setContractMode] = useState("specific");
  const [lots, setLots] = useState("");
  const [versions, setVersions] = useState<VersionOption[]>([]);
  const [stepResults, setStepResults] = useState<Record<string, PaperStepResult>>({});
  const [detail, setDetail] = useState<PaperOrderDetail | null>(null);
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);

  const [newName, setNewName] = useState("");
  const [newCapital, setNewCapital] = useState(DEFAULT_CAPITAL);
  const [depVersionId, setDepVersionId] = useState("");
  const [depDate, setDepDate] = useState("");
  const [depSlippage, setDepSlippage] = useState(DEFAULT_SLIPPAGE);
  const [depMode, setDepMode] = useState<"paper" | "paper-live">("paper");

  // Accounts, instruments, and every saved strategy version (labelled by strategy name and version).
  useEffect(() => {
    let active = true;
    Promise.all([
      listAccounts(),
      apiRequest<Instrument[]>(instrumentsUrl("", "ALL")),
      listStrategies().then((list) =>
        Promise.all(list.map(async (s) => ({ s, vs: await listVersions(s.id) }))),
      ),
    ])
      .then(([accs, insts, groups]) => {
        if (!active) {
          return;
        }
        setAccounts(accs);
        setAccountId((current) => current || accs[0]?.id || "");
        setInstrument((current) => current ?? insts.find((i) => i.symbol === "NIFTY 50") ?? insts[0] ?? null);
        const options = groups.flatMap(({ s, vs }) =>
          vs.map((v) => ({ id: v.id, label: `${s.name} v${v.version_int}` })),
        );
        setVersions(options);
        setDepVersionId((current) => current || options[0]?.id || "");
      })
      .catch((err: unknown) => {
        if (active) {
          setNotice(errorMessage(err));
        }
      });
    return () => {
      active = false;
    };
  }, []);

  // Switching account reloads its data and clears per-account transient state.
  useEffect(() => {
    if (!accountId) {
      setData(null);
      return;
    }
    let active = true;
    setStepResults({});
    setDetail(null);
    loadAccount(accountId)
      .then((d) => {
        if (active) {
          setData(d);
        }
      })
      .catch((err: unknown) => {
        if (active) {
          setNotice(errorMessage(err));
        }
      });
    return () => {
      active = false;
    };
  }, [accountId]);

  // Open live accounts refresh so P&L at mark and fills stay current (docs/20 section 5).
  const hasLive = data?.deployments.some((d) => d.mode === LIVE_MODE) ?? false;
  useEffect(() => {
    if (!accountId || !hasLive) {
      return;
    }
    const timer = window.setInterval(() => {
      loadAccount(accountId)
        .then(setData)
        .catch(() => undefined);
    }, LIVE_POLL_MS);
    return () => window.clearInterval(timer);
  }, [accountId, hasLive]);

  /** Runs one action on the selected account, then reloads its data (reconciliation included). */
  const runAction = async (task: () => Promise<string | void>) => {
    setBusy(true);
    setNotice("");
    try {
      const message = await task();
      if (message) {
        setNotice(message);
      }
    } catch (err) {
      setNotice(errorMessage(err));
    } finally {
      setBusy(false);
      if (accountId) {
        try {
          setData(await loadAccount(accountId));
        } catch (err) {
          setNotice(errorMessage(err));
        }
      }
    }
  };

  const onCreateAccount = async () => {
    if (!newName.trim()) {
      setNotice("Name the account");
      return;
    }
    const capitalError = validateCapital(newCapital);
    if (capitalError) {
      setNotice(capitalError);
      return;
    }
    setBusy(true);
    setNotice("");
    try {
      const created = await createAccount(newName.trim(), newCapital.trim());
      setAccounts((list) => [...list, created]);
      setNewName("");
      setAccountId(created.id);
      setNotice(`Created account ${created.name}`);
    } catch (err) {
      setNotice(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const onKillSwitch = (enabled: boolean) =>
    runAction(async () => {
      await setKillSwitch(accountId, enabled);
      return enabled ? "Kill switch on: new entries are blocked, exits still run" : "Kill switch off";
    });

  const onSaveLimits = (body: RiskProfileUpdate) =>
    runAction(async () => {
      await updateRiskProfile(accountId, body);
      return "Risk limits saved";
    });

  const onDeploy = () => {
    if (!depVersionId || !instrument) {
      setNotice("Save a strategy version and pick an instrument first");
      return;
    }
    const start = sessionStartIso(depDate);
    if (!start.ok) {
      setNotice(start.error);
      return;
    }
    const slippageError = validateSlippage(depSlippage);
    if (slippageError) {
      setNotice(slippageError);
      return;
    }
    void runAction(async () => {
      await createDeployment({
        account_id: accountId,
        strategy_version_id: depVersionId,
        instrument_id: instrument.id,
        from_ts: start.value,
        slippage_bps: depSlippage.trim(),
        contract_mode: contractMode,
        mode: depMode,
        ...(lots.trim() ? { lots: Number(lots) } : {}),
      });
      return "Deployment created. Step it to process bars.";
    });
  };

  const onStep = (dep: PaperDeployment) =>
    runAction(async () => {
      const result = await stepDeployment(dep.id);
      setStepResults((prev) => ({ ...prev, [dep.id]: result }));
      return stepSummary(result);
    });

  const onToggle = (dep: PaperDeployment) =>
    runAction(async () => {
      await setDeploymentEnabled(dep.id, !dep.enabled);
      return dep.enabled ? "Deployment paused" : "Deployment resumed";
    });

  const onDetails = async (order: PaperOrder) => {
    setBusy(true);
    setNotice("");
    try {
      setDetail(await getOrderDetail(order.id));
    } catch (err) {
      setNotice(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const versionLabel = (id: string) => versions.find((v) => v.id === id)?.label ?? id;

  return (
    <div className="paper">
      <LiveFeedPanel />
      <AlertsPanel />
      <section className="paper-section">
        <h2>Paper accounts</h2>
        <div className="bt-form">
          <label>
            Account
            <select
              aria-label="Paper account"
              value={accountId}
              onChange={(e) => setAccountId(e.target.value)}
              disabled={accounts.length === 0}
            >
              {accounts.length === 0 && <option value="">(create an account)</option>}
              {accounts.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.name}
                </option>
              ))}
            </select>
          </label>
          <label>
            New account name
            <input aria-label="Account name" value={newName} onChange={(e) => setNewName(e.target.value)} />
          </label>
          <label>
            Capital
            <input aria-label="Account capital" value={newCapital} onChange={(e) => setNewCapital(e.target.value)} />
          </label>
        </div>
        <div className="studio-row">
          <button type="button" onClick={() => void onCreateAccount()} disabled={busy}>
            Create account
          </button>
        </div>
      </section>

      {notice && (
        <p className="bt-error" role="alert">
          {notice}
        </p>
      )}

      {!data && <p className="muted">Create or select an account to start paper trading.</p>}

      {data && (
        <>
          <section className="paper-section">
            <div className="paper-head">
              <h2>{data.view.name}</h2>
              <span className="pill paper">PAPER</span>
            </div>
            <div className="bt-cards">
              <Card label="Capital" value={data.view.capital} />
              <Card label="Cash" value={data.view.cash} />
              <Card label="Equity (includes open positions at mark)" value={data.view.equity} />
              <Card label="Realized P&L" value={data.view.realized_pnl} tone={pnlTone(data.view.realized_pnl)} />
              <Card label="Kill switch" value={data.view.kill_switch ? "ON" : "OFF"} />
            </div>
            <div className="studio-row">
              <button
                type="button"
                onClick={() => void onKillSwitch(!data.view.kill_switch)}
                disabled={busy}
              >
                {data.view.kill_switch ? "Turn kill switch off" : "Turn kill switch on"}
              </button>
              <span className="muted small">Blocks new entries. Exits always run (D47).</span>
            </div>
            <RiskLimitsForm
              key={data.view.risk_profile.version}
              profile={data.view.risk_profile}
              onSave={(body) => void onSaveLimits(body)}
              busy={busy}
            />
            <h3>Open positions</h3>
            {data.view.positions.length === 0 ? (
              <p className="muted">No open positions.</p>
            ) : (
              <table className="bt-table" aria-label="Open positions">
                <thead>
                  <tr>
                    <th>Instrument</th>
                    <th className="num">Qty</th>
                    <th className="num">Avg price</th>
                    <th className="num">Mark</th>
                    <th className="num">Market value</th>
                    <th className="num">Blocked margin</th>
                    <th className="num">Unrealized</th>
                    <th className="num">Realized</th>
                  </tr>
                </thead>
                <tbody>
                  {data.view.positions.map((p) => (
                    <tr key={p.instrument_id}>
                      <td>{describeInstrument(p.instrument, p.instrument_id)}</td>
                      <td className="num">{p.net_qty}</td>
                      <td className="num">{p.avg_price}</td>
                      <td className="num">{p.mark_price}</td>
                      <td className="num">{p.market_value}</td>
                      <td className="num">{p.blocked_margin}</td>
                      <td className={`num paper-tone-${pnlTone(p.unrealized_pnl)}`}>
                        {p.unrealized_pnl}
                      </td>
                      <td className={`num paper-tone-${pnlTone(p.realized_pnl)}`}>{p.realized_pnl}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </section>

          <section className="paper-section">
            <h3>Reconciliation</h3>
            <p className="paper-recon" data-ok={reconcileLabel(data.recon).ok ? "true" : "false"}>
              {reconcileLabel(data.recon).text}
            </p>
            <ul className="paper-checks">
              {data.recon.checks.map((c) => (
                <li key={c.name} data-ok={c.ok ? "true" : "false"}>
                  <strong>{c.name}</strong>: {c.detail}
                </li>
              ))}
            </ul>
            <p className="muted small">
              Cash in ledger {data.recon.cash.ledger}, expected from executions {data.recon.cash.expected}.
            </p>
          </section>

          <section className="paper-section">
            <h3>Deployments</h3>
            <div className="bt-form">
              <label>
                Strategy version
                <select
                  aria-label="Strategy version"
                  value={depVersionId}
                  onChange={(e) => setDepVersionId(e.target.value)}
                  disabled={versions.length === 0}
                >
                  {versions.length === 0 && <option value="">(save a version first)</option>}
                  {versions.map((v) => (
                    <option key={v.id} value={v.id}>
                      {v.label}
                    </option>
                  ))}
                </select>
              </label>
              <InstrumentPicker label="Instrument" selected={instrument} onSelect={setInstrument} />
              <label>
                Deployment mode
                <select
                  aria-label="Deployment mode"
                  value={depMode}
                  onChange={(e) => setDepMode(e.target.value as "paper" | "paper-live")}
                >
                  <option value="paper">paper (manual steps)</option>
                  <option value="paper-live">paper-live (Flattrade data, paper fills)</option>
                </select>
              </label>
              <label>
                Contract
                <select aria-label="Contract mode" value={contractMode} onChange={(e) => setContractMode(e.target.value)}>
                  <option value="specific">specific</option>
                  <option value="continuous">continuous</option>
                </select>
              </label>
              <label>
                Lots
                <input aria-label="Lots" value={lots} onChange={(e) => setLots(e.target.value)} placeholder="optional" />
              </label>
              <label>
                Start date (IST, 09:15 session open)
                <input type="date" aria-label="Start date" value={depDate} onChange={(e) => setDepDate(e.target.value)} />
              </label>
              <label>
                Slippage (bps)
                <input
                  aria-label="Deployment slippage bps"
                  value={depSlippage}
                  onChange={(e) => setDepSlippage(e.target.value)}
                />
              </label>
            </div>
            {depMode === LIVE_MODE && (
              <p className="muted">
                Live paper: real market data, paper fills only. No real orders are placed.
              </p>
            )}
            <div className="studio-row">
              <button type="button" onClick={onDeploy} disabled={busy}>
                Deploy strategy
              </button>
            </div>
            {(contractMode === "continuous" ||
              instrument?.segment === "FUT" ||
              instrument?.segment === "OPT" ||
              data.deployments.some((d) => d.cost_model_id === "in_fno_v1")) && (
              <p className="muted">
                Rates to review: F&O charges and margin percents are placeholders, not an official schedule.
                {" "}
                {ivNote("in_fno_v1")}
              </p>
            )}

            {data.deployments.length === 0 ? (
              <p className="muted">No deployments yet.</p>
            ) : (
              <table className="bt-table" aria-label="Deployments">
                <thead>
                  <tr>
                    <th>Instrument</th>
                    <th>Version</th>
                    <th>Status</th>
                    <th>Cursor (IST)</th>
                    <th>Last step</th>
                    <th>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {data.deployments.map((dep) => (
                    <tr key={dep.id}>
                      <td>
                        {describeInstrument(dep.instrument, dep.instrument_id)}
                        {liveModeBadge(dep.mode) !== null && (
                          <span className="live-badge">{liveModeBadge(dep.mode)}</span>
                        )}
                      </td>
                      <td>{versionLabel(dep.strategy_version_id)}</td>
                      <td>{deploymentStatus(dep)}</td>
                      <td>{ist(dep.cursor_ts)}</td>
                      <td>{stepResults[dep.id] ? stepSummary(stepResults[dep.id]) : "--"}</td>
                      <td>
                        <div className="paper-actions">
                          <button type="button" onClick={() => void onStep(dep)} disabled={busy || !dep.enabled || !canManuallyStep(dep.mode)}>
                            Step
                          </button>
                          <button type="button" onClick={() => void onToggle(dep)} disabled={busy}>
                            {dep.enabled ? "Pause" : "Resume"}
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </section>

          <section className="paper-section">
            <h3>Orders</h3>
            {data.orders.length === 0 ? (
              <p className="muted">No orders yet.</p>
            ) : (
              <table className="bt-table" aria-label="Orders">
                <thead>
                  <tr>
                    <th>Decided (IST)</th>
                    <th>Instrument</th>
                    <th>Side</th>
                    <th className="num">Qty</th>
                    <th className="num">Ref price</th>
                    <th>Status</th>
                    <th>Reason</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {data.orders.map((o) => (
                    <tr key={o.id}>
                      <td>{ist(o.decided_ts)}</td>
                      <td>{describeInstrument(o.instrument, o.instrument_id)}</td>
                      <td>{o.side}</td>
                      <td className="num">{o.qty}</td>
                      <td className="num">{o.ref_price ?? "--"}</td>
                      <td>{o.status}</td>
                      <td>{o.reason}</td>
                      <td>
                        <button type="button" onClick={() => void onDetails(o)} disabled={busy}>
                          Details
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}

            {detail && (
              <div className="paper-detail">
                <div className="paper-head">
                  <h4>
                    {detail.side} {detail.qty}{" "}
                    {describeInstrument(detail.instrument, detail.instrument_id)}: {detail.status}
                  </h4>
                  <button type="button" onClick={() => setDetail(null)}>
                    Close
                  </button>
                </div>
                <table className="bt-table" aria-label="Order events">
                  <thead>
                    <tr>
                      <th>#</th>
                      <th>Event</th>
                      <th>Time (IST)</th>
                      <th>Payload</th>
                    </tr>
                  </thead>
                  <tbody>
                    {detail.events.map((e) => (
                      <tr key={e.seq}>
                        <td>{e.seq}</td>
                        <td>{e.event_type}</td>
                        <td>{ist(e.ts_utc)}</td>
                        <td>{e.payload ? JSON.stringify(e.payload) : ""}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                {detail.executions.length > 0 && (
                  <table className="bt-table" aria-label="Executions">
                    <thead>
                      <tr>
                        <th>#</th>
                        <th>Side</th>
                        <th className="num">Qty</th>
                        <th className="num">Price</th>
                        <th className="num">Fee</th>
                      </tr>
                    </thead>
                    <tbody>
                      {detail.executions.map((x) => (
                        <tr key={x.seq}>
                          <td>{x.seq}</td>
                          <td>{x.side}</td>
                          <td className="num">{x.qty}</td>
                          <td className="num">{x.price}</td>
                          <td className="num">{x.fee}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </div>
            )}
          </section>

          <section className="paper-section">
            <h3>Risk events</h3>
            {data.risk.length === 0 ? (
              <p className="muted">No risk events.</p>
            ) : (
              <table className="bt-table" aria-label="Risk events">
                <thead>
                  <tr>
                    <th>Time (IST)</th>
                    <th>Rule</th>
                    <th>Decision</th>
                    <th>Reason</th>
                  </tr>
                </thead>
                <tbody>
                  {data.risk.map((r) => (
                    <tr key={r.seq}>
                      <td>{ist(r.ts_utc)}</td>
                      <td>{r.rule}</td>
                      <td>{r.decision}</td>
                      <td>{r.reason}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </section>

          <section className="paper-section">
            <h3>Cash ledger</h3>
            {data.ledger.length === 0 ? (
              <p className="muted">No ledger entries.</p>
            ) : (
              <table className="bt-table" aria-label="Cash ledger">
                <thead>
                  <tr>
                    <th>#</th>
                    <th>Type</th>
                    <th>Time (IST)</th>
                    <th className="num">Amount</th>
                    <th className="num">Balance</th>
                  </tr>
                </thead>
                <tbody>
                  {data.ledger.map((row) => (
                    <tr key={row.seq}>
                      <td>{row.seq}</td>
                      <td>{row.entry_type}</td>
                      <td>{ist(row.ts_utc)}</td>
                      <td className={`num paper-tone-${pnlTone(row.amount)}`}>{row.amount}</td>
                      <td className="num">{row.balance_after}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </section>
        </>
      )}
    </div>
  );
}
