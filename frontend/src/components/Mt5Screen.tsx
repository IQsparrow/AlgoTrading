import { useCallback, useEffect, useRef, useState } from "react";
import { errorMessage } from "../api/client";
import { createMt5Connection, deleteMt5Connection, listMt5Connections, rotateMt5Token, type Mt5Connection } from "../api/mt5";
import { DELETE_CONSEQUENCE, POLL_MS, ROTATE_CONSEQUENCE, TOKEN_WARNING } from "../lib/mt5";
import { Mt5ConnectionCard } from "./Mt5ConnectionCard";
import { Mt5HowTo } from "./Mt5HowTo";
import { Badge } from "./ui/Badge";
import { Banner } from "./ui/Banner";
import { Button } from "./ui/Button";
import { ConfirmDialog } from "./ui/ConfirmDialog";
import { EmptyState } from "./ui/EmptyState";
import { FormField } from "./ui/FormField";
import { ModalSurface } from "./ui/ModalSurface";
import { Toast } from "./ui/Toast";

interface ShownToken {
  label: string;
  token: string;
}

/** MT5 connections (MT5-01, docs/29): demo accounts only. Orders are off in this step. */
export function Mt5Screen() {
  const [items, setItems] = useState<Mt5Connection[] | null>(null);
  const [loadError, setLoadError] = useState("");
  const [label, setLabel] = useState("");
  const [creating, setCreating] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [rotating, setRotating] = useState<Mt5Connection | null>(null);
  const [deleting, setDeleting] = useState<Mt5Connection | null>(null);
  const [shown, setShown] = useState<ShownToken | null>(null);
  const [toast, setToast] = useState<{ message: string; tone: "success" | "error" } | null>(null);
  const inFlight = useRef(false);

  const refresh = useCallback(async () => {
    if (inFlight.current) return;
    inFlight.current = true;
    try {
      const next = await listMt5Connections();
      setItems(next.items);
      setLoadError("");
    } catch (err) {
      setLoadError(errorMessage(err));
    } finally {
      inFlight.current = false;
    }
  }, []);

  useEffect(() => {
    let active = true;
    const tick = () => {
      if (active) void refresh();
    };
    tick();
    const timer = window.setInterval(tick, POLL_MS);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [refresh]);

  async function create() {
    const name = label.trim();
    if (name === "") return;
    setCreating(true);
    try {
      const made = await createMt5Connection(name);
      setLabel("");
      setShown({ label: made.connection.label, token: made.token });
      await refresh();
    } catch (err) {
      setToast({ message: errorMessage(err), tone: "error" });
    } finally {
      setCreating(false);
    }
  }

  async function rotate() {
    if (!rotating) return;
    const target = rotating;
    setBusyId(target.id);
    try {
      const made = await rotateMt5Token(target.id);
      setRotating(null);
      setShown({ label: target.label, token: made.token });
    } catch (err) {
      setRotating(null);
      setToast({ message: errorMessage(err), tone: "error" });
    } finally {
      setBusyId(null);
    }
  }

  async function remove() {
    if (!deleting) return;
    const target = deleting;
    setBusyId(target.id);
    try {
      await deleteMt5Connection(target.id);
      setDeleting(null);
      setToast({ message: `Deleted ${target.label}.`, tone: "success" });
      await refresh();
    } catch (err) {
      setDeleting(null);
      setToast({ message: errorMessage(err), tone: "error" });
    } finally {
      setBusyId(null);
    }
  }

  async function copy(text: string) {
    try {
      await navigator.clipboard.writeText(text);
      setToast({ message: "Token copied.", tone: "success" });
    } catch {
      setToast({ message: "Could not copy. Select the token and copy it by hand.", tone: "error" });
    }
  }

  return (
    <div className="connections-page mt5-page">
      <div className="deployment-page-head">
        <div>
          <h2>MT5 <Badge variant="paper">DEMO ONLY</Badge></h2>
          <p className="ui-field-hint">Connect an MT5 demo account through the bridge program. Prices and the account show here. Orders are off in this step.</p>
        </div>
      </div>

      <section className="ui-card" aria-label="New connection">
        <h3>New connection</h3>
        <div className="mt5-new">
          <FormField label="Label" value={label} onValueChange={setLabel} maxLength={64} placeholder="Vantage demo" disabled={creating} />
          <Button variant="primary" onClick={() => void create()} busy={creating} busyLabel="Creating..." disabled={label.trim() === ""}>New connection</Button>
        </div>
      </section>

      {loadError && <Banner tone="danger" text={loadError} action={{ label: "Retry", onClick: () => void refresh() }} />}
      {items === null && !loadError && <p className="ui-field-hint" role="status">Loading connections...</p>}
      {items !== null && items.length === 0 && <EmptyState message="No MT5 connections yet. Create one, then follow How to connect." />}
      {items !== null && items.length > 0 && (
        <div className="mt5-list" aria-label="MT5 connections">
          {items.map((c) => (
            <Mt5ConnectionCard key={c.id} connection={c} busy={busyId === c.id}
              onNewToken={() => setRotating(c)} onDelete={() => setDeleting(c)} />
          ))}
        </div>
      )}

      <Mt5HowTo />

      <ModalSurface open={shown !== null} title="Pairing token" onClose={() => setShown(null)}>
        {shown && (
          <div className="mt5-token" role="group" aria-label="New pairing token">
            <Banner tone="warn" text={TOKEN_WARNING} />
            <p className="ui-field-hint">Paste this into the bridge's inputs for {shown.label}.</p>
            <code className="mt5-token-value" aria-label="Pairing token">{shown.token}</code>
            <div className="ui-dialog-actions">
              <Button onClick={() => void copy(shown.token)}>Copy</Button>
              <Button variant="primary" onClick={() => setShown(null)}>Done, I copied it</Button>
            </div>
          </div>
        )}
      </ModalSurface>

      <ConfirmDialog open={rotating !== null} title="New token" consequence={ROTATE_CONSEQUENCE} confirmLabel="Make a new token"
        onConfirm={() => void rotate()} onClose={() => setRotating(null)} busy={busyId !== null} />
      <ConfirmDialog open={deleting !== null} title="Delete connection" consequence={DELETE_CONSEQUENCE} confirmLabel="Delete"
        onConfirm={() => void remove()} onClose={() => setDeleting(null)} busy={busyId !== null} />

      {toast && <Toast message={toast.message} tone={toast.tone} onDismiss={() => setToast(null)} />}
    </div>
  );
}
