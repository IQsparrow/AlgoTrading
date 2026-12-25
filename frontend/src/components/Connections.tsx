import { Fragment, useCallback, useEffect, useState } from "react";
import {
  checkConnection,
  createConnection,
  deleteConnection,
  getLiveDiagnostics,
  getLiveLoginUrl,
  getLiveStatus,
  listBrokers,
  listConnections,
  logoutLive,
  setConnectionLive,
  updateConnection,
  type BrokerConnection,
  type BrokerInfo,
  type CreateConnectionBody,
  type LiveStatus,
  type UpdateConnectionBody,
} from "../api/connections";
import { listInstruments } from "../api/market";
import type { Instrument } from "../api/types";
import { feedReason, pickCurrentFuture, sessionState, wireExchange } from "../lib/brokerSession";
import { DEFAULT_UNDERLYING, todayIst } from "../lib/chain";
import { callbackNotice, STATUS_POLL_MS } from "../lib/live";
import {
  canBeLive,
  canConnect,
  checkOutcome,
  configRows,
  errorText,
  lastCheckLine,
  restartBanner,
  secretsLine,
  type Tone,
} from "../lib/connections";
import { formatAsOf } from "../lib/market";
import { ownerGate } from "../lib/shell";
import { ConnectionForm } from "./ConnectionForm";
import { ContractFilesCard } from "./ContractFilesCard";
import { InstrumentPicker } from "./InstrumentPicker";
import { Badge } from "./ui/Badge";
import { Banner } from "./ui/Banner";
import { Button } from "./ui/Button";
import { ConfirmDialog } from "./ui/ConfirmDialog";
import { Drawer } from "./ui/Drawer";
import { EmptyState } from "./ui/EmptyState";
import { enumLabel } from "../lib/format";

type Editing = { kind: "add" } | { kind: "edit"; id: string } | null;

/** Connections (A-01/A-02): saved broker connections, one live at a time. Secrets are write-only. */
export function Connections({ role = null }: { role?: string | null }) {
  const gate = ownerGate(role);
  const [deleting, setDeleting] = useState<BrokerConnection | null>(null);
  const [brokers, setBrokers] = useState<BrokerInfo[]>([]);
  const [connections, setConnections] = useState<BrokerConnection[] | null>(null);
  const [status, setStatus] = useState<LiveStatus | null>(null);
  const [error, setError] = useState("");
  const [editing, setEditing] = useState<Editing>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [results, setResults] = useState<Record<string, { tone: Tone; text: string }>>({});
  const [diagnostics, setDiagnostics] = useState<string | null>(null);
  // Diagnostics needs one instrument with a broker token; it starts on the NIFTY current-month future.
  const [diagInstrument, setDiagInstrument] = useState<Instrument | null>(null);
  const [diagDefault, setDiagDefault] = useState<"loading" | "found" | "none" | "failed">("loading");
  const [notice] = useState<string | null>(() => callbackNotice(window.location.search));

  useEffect(() => {
    if (window.location.search.includes("flattrade=")) {
      window.history.replaceState(null, "", window.location.pathname);
    }
  }, []);

  const reload = useCallback(async () => {
    const [b, c] = await Promise.all([listBrokers(), listConnections()]);
    setBrokers(b.items);
    setConnections(c.items);
  }, []);

  useEffect(() => {
    reload().catch((err: unknown) => {
      setConnections([]);
      setError(errorText(err));
    });
  }, [reload]);

  useEffect(() => {
    let active = true;
    listInstruments({ segment: "FUT", underlying: DEFAULT_UNDERLYING, limit: 50 })
      .then((list) => {
        if (!active) return;
        const pick = pickCurrentFuture(list, todayIst());
        setDiagInstrument((current) => current ?? pick);
        setDiagDefault(pick === null ? "none" : "found");
      })
      .catch(() => active && setDiagDefault("failed"));
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    let active = true;
    const load = () => {
      getLiveStatus()
        .then((next) => active && setStatus(next))
        .catch(() => active && setStatus(null));
    };
    load();
    const timer = window.setInterval(load, STATUS_POLL_MS);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, []);

  /** Runs one row action with that row disabled and any failure shown above the list. */
  async function act(id: string, action: () => Promise<void>) {
    setBusyId(id);
    setError("");
    try {
      await action();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusyId(null);
    }
  }

  async function onCreate(body: CreateConnectionBody) {
    await createConnection(body);
    await reload();
    setEditing(null);
  }

  async function onUpdate(id: string, body: UpdateConnectionBody) {
    await updateConnection(id, body);
    await reload();
    setEditing(null);
  }

  const onTest = (c: BrokerConnection) =>
    act(c.id, async () => {
      const outcome = checkOutcome(await checkConnection(c.id));
      setResults((prev) => ({ ...prev, [c.id]: outcome }));
      await reload();
    });

  const onSetLive = (c: BrokerConnection, live: boolean) =>
    act(c.id, async () => {
      await setConnectionLive(c.id, live);
      await reload();
      setStatus(await getLiveStatus());
    });

  const onConnect = (c: BrokerConnection) =>
    act(c.id, async () => {
      const { url } = await getLiveLoginUrl();
      window.location.assign(url);
    });

  const onDelete = (c: BrokerConnection) =>
    act(c.id, async () => {
      await deleteConnection(c.id);
      await reload();
      setDeleting(null);
    });

  const onDisconnect = () =>
    act("session", async () => {
      await logoutLive();
      setStatus(await getLiveStatus());
    });

  const diagToken = diagInstrument?.instrument_token ?? null;
  const onDiagnostics = () =>
    act("diagnostics", async () => {
      if (diagInstrument === null || !diagToken) return;
      setDiagnostics(JSON.stringify(await getLiveDiagnostics(diagToken, wireExchange(diagInstrument)), null, 2));
    });
  const diagHint =
    diagInstrument === null
      ? diagDefault === "loading"
        ? "Finding the NIFTY current-month future..."
        : `${diagDefault === "failed" ? "Could not look up the NIFTY future." : "No NIFTY future with a broker token is listed (import the contract files)."} Pick an instrument.`
      : !diagToken
        ? `${diagInstrument.symbol} has no broker token; pick a real instrument.`
        : `Checks ${diagInstrument.symbol} on ${wireExchange(diagInstrument)}.`;
  const session = status === null ? null : sessionState(status);

  const banner = restartBanner(status);
  const editingConnection =
    editing?.kind === "edit" ? (connections?.find((c) => c.id === editing.id) ?? null) : null;
  const formOpen = editing !== null && brokers.length > 0 && (editing.kind === "add" || editingConnection !== null);

  return (
    <div className="connections-page">
      <div className="deployment-page-head">
        <div>
          <h2>Connections</h2>
          <p className="ui-field-hint">
            Keys are saved encrypted and are never shown again. Only one connection is live at a time. These connections give market
            data only; no orders are sent.
          </p>
        </div>
        <div className="connections-head-actions">
          <Badge variant="paper">PAPER</Badge>
          <Button variant="primary" onClick={() => setEditing({ kind: "add" })} disabled={brokers.length === 0}>
            Add broker
          </Button>
        </div>
      </div>
      {notice !== null && <Banner tone="info" text={notice} />}
      {banner !== null && <Banner tone="warn" text={banner} />}
      {error !== "" && <Banner tone="danger" text={error} />}

      {status !== null && (
        <section className="ui-card" aria-label="Live session">
          <div className="deployment-page-head">
            <h3>Live session{status.broker_id ? ` (${enumLabel(status.broker_id)})` : ""}</h3>
            <div className="connections-actions">
              <Button onClick={() => void onDisconnect()} disabled={gate.disabled || !status.session.connected || busyId === "session"} title={gate.hint ?? undefined}>
                Disconnect
              </Button>
              <Button onClick={() => void onDiagnostics()} disabled={gate.disabled || !diagToken} busy={busyId === "diagnostics"} title={gate.hint ?? diagHint}>
                Diagnostics
              </Button>
              {gate.hint !== null && <span className="ui-field-hint">{gate.hint}</span>}
            </div>
          </div>
          <dl className="live-status">
            <dt>Session</dt>
            <dd>{session?.text}</dd>
            <dt>Feed</dt>
            <dd>
              {enumLabel(status.feed.state)}
              {status.feed.stale ? " (stale)" : ""}: {feedReason(status)}
              {status.feed.last_error !== "" ? ` · last error: ${status.feed.last_error}` : ""}
            </dd>
          </dl>
          <div className="conn-diagnostics-pick">
            <InstrumentPicker label="Diagnostics instrument" selected={diagInstrument} onSelect={setDiagInstrument} disabled={gate.disabled} />
            <p className="ui-field-hint">{diagHint}</p>
          </div>
          {diagnostics !== null && <pre className="conn-diagnostics">{diagnostics}</pre>}
        </section>
      )}

      {connections === null && error === "" && <p className="ui-field-hint" role="status">Loading connections...</p>}
      {connections !== null && connections.length === 0 && (
        <EmptyState message="No broker is connected yet. Add one to get live market data." action={brokers.length > 0 ? { label: "Add broker", onClick: () => setEditing({ kind: "add" }) } : undefined} />
      )}
      <ul className="conn-list">
        {(connections ?? []).map((c) => {
          const broker = brokers.find((b) => b.id === c.broker_id);
          const result = results[c.id];
          const busy = busyId === c.id;
          return (
            <li key={c.id} className="ui-card conn-card">
              <div className="deployment-page-head">
                <h3>
                  {c.label} <span className="ui-field-hint">{c.broker_name}</span>{" "}
                  {c.is_live && <Badge variant="live-paper">LIVE{c.live_since ? ` since ${formatAsOf(c.live_since)}` : ""}</Badge>}
                </h3>
                <div className="connections-actions">
                  <Button onClick={() => void onTest(c)} disabled={busy}>Test</Button>
                  {canBeLive(c, broker) && (
                    <Button onClick={() => void onSetLive(c, !c.is_live)} disabled={busy || gate.disabled} title={gate.hint ?? undefined}>
                      {c.is_live ? "Stop live" : "Set live"}
                    </Button>
                  )}
                  {canConnect(c, broker) && (
                    <Button onClick={() => void onConnect(c)} disabled={busy || gate.disabled} title={gate.hint ?? undefined}>
                      Connect
                    </Button>
                  )}
                  <Button onClick={() => setEditing({ kind: "edit", id: c.id })} disabled={busy}>Edit</Button>
                  <Button variant="danger" onClick={() => setDeleting(c)} disabled={busy}>Delete</Button>
                  {gate.hint !== null && <span className="ui-field-hint">{gate.hint}</span>}
                </div>
              </div>
              {broker !== undefined && (
                <div className="conn-meta">
                  <div className="chip-row">
                    {broker.capabilities.map((cap) => (
                      <Badge key={cap} variant="status">{cap}</Badge>
                    ))}
                  </div>
                  <p className="ui-field-hint">
                    Data cost: {broker.data_cost}
                    {broker.daily_login ? " · Log in every trading day." : ""}
                  </p>
                  {broker.notes !== "" && <p className="ui-field-hint">{broker.notes}</p>}
                </div>
              )}
              {configRows(broker, c).length > 0 && (
                <dl className="live-status">
                  {configRows(broker, c).map((row) => (
                    <Fragment key={row.label}>
                      <dt>{row.label}</dt>
                      <dd>{row.value}</dd>
                    </Fragment>
                  ))}
                </dl>
              )}
              {c.secrets_readable ? <p className="ui-field-hint">{secretsLine(c)}</p> : <Banner tone="danger" text={secretsLine(c)} />}
              <p className="ui-field-hint">{lastCheckLine(c)}</p>
              {result !== undefined && <Banner tone={result.tone === "error" ? "danger" : "info"} text={result.text} />}
            </li>
          );
        })}
      </ul>

      <ContractFilesCard role={role} />

      <Drawer open={formOpen} title={editing?.kind === "edit" ? `Edit ${editingConnection?.label ?? "connection"}` : "Add a broker"} onClose={() => setEditing(null)}>
        {formOpen && editing !== null && (
          <ConnectionForm
            key={editing.kind === "edit" ? editing.id : "add"}
            brokers={brokers}
            connection={editingConnection}
            onCreate={onCreate}
            onUpdate={onUpdate}
            onCancel={() => setEditing(null)}
          />
        )}
      </Drawer>
      <ConfirmDialog
        open={deleting !== null}
        title="Delete connection"
        consequence={`Delete connection "${deleting?.label ?? ""}"? Its saved keys are removed.`}
        confirmLabel="Delete"
        busy={deleting !== null && busyId === deleting.id}
        onClose={() => setDeleting(null)}
        onConfirm={() => deleting !== null && void onDelete(deleting)}
      />
    </div>
  );
}
