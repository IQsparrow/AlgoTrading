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
import { callbackNotice, STATUS_POLL_MS } from "../lib/live";
import {
  canConnect,
  checkOutcome,
  configRows,
  errorText,
  lastCheckLine,
  restartBanner,
  secretsLine,
  sessionLine,
  type Tone,
} from "../lib/connections";
import { formatAsOf } from "../lib/market";
import { ConnectionForm } from "./ConnectionForm";

type Editing = { kind: "add" } | { kind: "edit"; id: string } | null;

/** Connections (A-01/A-02): saved broker connections, one live at a time. Secrets are write-only. */
export function Connections() {
  const [brokers, setBrokers] = useState<BrokerInfo[]>([]);
  const [connections, setConnections] = useState<BrokerConnection[] | null>(null);
  const [status, setStatus] = useState<LiveStatus | null>(null);
  const [error, setError] = useState("");
  const [editing, setEditing] = useState<Editing>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [results, setResults] = useState<Record<string, { tone: Tone; text: string }>>({});
  const [diagnostics, setDiagnostics] = useState<string | null>(null);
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

  const onDelete = (c: BrokerConnection) => {
    if (!window.confirm(`Delete connection "${c.label}"? Its saved keys are removed.`)) {
      return;
    }
    return act(c.id, async () => {
      await deleteConnection(c.id);
      await reload();
    });
  };

  const onDisconnect = () =>
    act("session", async () => {
      await logoutLive();
      setStatus(await getLiveStatus());
    });

  const onDiagnostics = () =>
    act("diagnostics", async () => {
      setDiagnostics(JSON.stringify(await getLiveDiagnostics(), null, 2));
    });

  const banner = restartBanner(status);
  const editingConnection =
    editing?.kind === "edit" ? (connections?.find((c) => c.id === editing.id) ?? null) : null;

  return (
    <div className="paper">
      <div className="paper-head">
        <h2>
          Connections <span className="pill paper">PAPER</span>
        </h2>
        <button
          type="button"
          onClick={() => setEditing({ kind: "add" })}
          disabled={editing !== null || brokers.length === 0}
        >
          Add broker
        </button>
      </div>
      <p className="muted small">
        Keys are saved encrypted and are never shown again. Only one connection is live at a time.
        These connections give market data only; no orders are sent.
      </p>
      {notice !== null && <p role="status">{notice}</p>}
      {banner !== null && (
        <p className="live-banner" role="alert">
          {banner}
        </p>
      )}
      {error !== "" && (
        <p className="error" role="alert">
          {error}
        </p>
      )}

      {status !== null && (
        <section className="paper-section" aria-label="Live session">
          <div className="paper-head">
            <h3>Live session{status.broker_id ? ` (${status.broker_id})` : ""}</h3>
            <div className="paper-actions">
              <button
                type="button"
                onClick={() => void onDisconnect()}
                disabled={!status.session.connected || busyId === "session"}
              >
                Disconnect
              </button>
              <button type="button" onClick={() => void onDiagnostics()} disabled={busyId === "diagnostics"}>
                Diagnostics
              </button>
            </div>
          </div>
          <dl className="live-status">
            <dt>Session</dt>
            <dd>{sessionLine(status)}</dd>
            <dt>Feed</dt>
            <dd>
              {status.feed.state}
              {status.feed.stale ? " (stale)" : ""}
            </dd>
          </dl>
          {diagnostics !== null && <pre className="conn-diagnostics">{diagnostics}</pre>}
        </section>
      )}

      {editing !== null && brokers.length > 0 && (editing.kind === "add" || editingConnection !== null) && (
        <ConnectionForm
          key={editing.kind === "edit" ? editing.id : "add"}
          brokers={brokers}
          connection={editingConnection}
          onCreate={onCreate}
          onUpdate={onUpdate}
          onCancel={() => setEditing(null)}
        />
      )}

      {connections === null && <p className="muted">Loading connections...</p>}
      {connections !== null && connections.length === 0 && (
        <p className="muted">No broker is connected yet. Add one to get live market data.</p>
      )}
      <ul className="conn-list">
        {(connections ?? []).map((c) => {
          const broker = brokers.find((b) => b.id === c.broker_id);
          const result = results[c.id];
          const busy = busyId === c.id;
          return (
            <li key={c.id} className="paper-section conn-card">
              <div className="paper-head">
                <h3>
                  {c.label} <span className="muted small">{c.broker_name}</span>
                  {c.is_live && (
                    <span className="live-badge">
                      LIVE{c.live_since ? ` since ${formatAsOf(c.live_since)}` : ""}
                    </span>
                  )}
                </h3>
                <div className="paper-actions">
                  <button type="button" onClick={() => void onTest(c)} disabled={busy}>
                    Test
                  </button>
                  <button type="button" onClick={() => void onSetLive(c, !c.is_live)} disabled={busy}>
                    {c.is_live ? "Stop live" : "Set live"}
                  </button>
                  {canConnect(c, broker) && (
                    <button type="button" onClick={() => void onConnect(c)} disabled={busy}>
                      Connect
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() => setEditing({ kind: "edit", id: c.id })}
                    disabled={busy || editing !== null}
                  >
                    Edit
                  </button>
                  <button type="button" onClick={() => void onDelete(c)} disabled={busy}>
                    Delete
                  </button>
                </div>
              </div>
              {broker !== undefined && (
                <div className="conn-meta">
                  <div className="chip-row">
                    {broker.capabilities.map((cap) => (
                      <span key={cap} className="pill data">
                        {cap}
                      </span>
                    ))}
                  </div>
                  <p className="muted small">
                    Data cost: {broker.data_cost}
                    {broker.daily_login ? " · Log in every trading day." : ""}
                  </p>
                  {broker.notes !== "" && <p className="muted small">{broker.notes}</p>}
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
              <p className={c.secrets_readable ? "muted small" : "error small"}>{secretsLine(c)}</p>
              <p className="muted small">{lastCheckLine(c)}</p>
              {result !== undefined && (
                <p role="status" className={result.tone === "error" ? "error" : undefined}>
                  {result.text}
                </p>
              )}
            </li>
          );
        })}
      </ul>
    </div>
  );
}
