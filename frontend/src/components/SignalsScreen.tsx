import { useCallback, useEffect, useState } from "react";
import { errorMessage } from "../api/client";
import {
  getDeploymentSignals, listAccounts, listDeployments, revokeSignalToken, rotateSignalToken, submitSignal,
  type SignalAction, type SignalToken,
} from "../api/paper";
import { listStrategies, listVersions } from "../api/strategies";
import type { PaperDeployment, PaperSignal } from "../api/types";
import { formatAsOf } from "../lib/market";
import { describeInstrument } from "../lib/paper";
import {
  INDEX_HINT, SIGNAL_ACTIONS, TIMING_NOTE, RULES_NOTE, isIndexDeployment, isOutsideSignal, signalAtIso, waitingLine, signalConfirm, statusBadge, webhookBodyText, webhookUrl,
} from "../lib/signals";
import type { ViewId } from "../lib/nav";
import { Badge } from "./ui/Badge";
import { Banner } from "./ui/Banner";
import { Button } from "./ui/Button";
import { ConfirmDialog } from "./ui/ConfirmDialog";
import { DataTable } from "./ui/DataTable";
import { EmptyState } from "./ui/EmptyState";
import { FormField } from "./ui/FormField";
import { SelectField } from "./ui/SelectField";
import { Toast } from "./ui/Toast";
import { HelpTip } from "./ui/HelpTip";
import { InlineNote } from "./ui/InlineNote";
import { enumLabel } from "../lib/format";
import { forSide } from "../lib/strategyMarket";

interface Item {
  deployment: PaperDeployment;
  label: string;
}

/** Signals (B-22): send outside signals to a paper deployment, read them back, manage the webhook token. */
export function SignalsScreen({ onOpen }: { onOpen?: (view: ViewId) => void }) {
  const [items, setItems] = useState<Item[] | null>(null);
  const [error, setError] = useState("");
  const [selectedId, setSelectedId] = useState("");
  const [signals, setSignals] = useState<PaperSignal[] | null>(null);
  const [signalsError, setSignalsError] = useState("");
  const [retry, setRetry] = useState(0);
  const [note, setNote] = useState("");
  const [at, setAt] = useState("");
  const [sentWaiting, setSentWaiting] = useState<string | null>(null);
  const [pending, setPending] = useState<SignalAction | null>(null);
  const [revoking, setRevoking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [token, setToken] = useState<SignalToken | null>(null);
  const [toast, setToast] = useState<{ message: string; tone: "success" | "error" } | null>(null);

  useEffect(() => {
    let active = true;
    setError("");
    Promise.all([listAccounts(), listStrategies().then((list) => Promise.all(forSide(list, "india").map(async (s) => ({ s, versions: await listVersions(s.id) }))))])
      .then(async ([accounts, groups]) => {
        const versionName = new Map(groups.flatMap((g) => g.versions.map((v) => [v.id, `${g.s.name} v${v.version_int}`] as const)));
        const lists = await Promise.all(accounts.map(async (a) => (await listDeployments(a.id)).map((d) => ({ a, d }))));
        if (!active) return;
        const found = lists.flat().filter(({ d }) => isOutsideSignal(d)).map(({ a, d }) => ({
          deployment: d,
          label: `${a.name} · ${describeInstrument(d.instrument, "Instrument unavailable")} · ${versionName.get(d.strategy_version_id) ?? "Version unavailable"} · ${d.mode === "paper-live" ? "Live paper" : "Paper"}`,
        }));
        setItems(found);
        setSelectedId((current) => (found.some((i) => i.deployment.id === current) ? current : (found[0]?.deployment.id ?? "")));
      })
      .catch((err: unknown) => active && setError(errorMessage(err)));
    return () => { active = false; };
  }, [retry]);

  const loadSignals = useCallback(() => {
    if (!selectedId) return () => undefined;
    let active = true;
    setSignals(null);
    setSignalsError("");
    getDeploymentSignals(selectedId)
      .then((r) => active && setSignals(r.items))
      .catch((err: unknown) => active && setSignalsError(errorMessage(err)));
    return () => { active = false; };
  }, [selectedId]);

  useEffect(() => loadSignals(), [loadSignals, retry]);
  useEffect(() => { setToken(null); setSentWaiting(null); }, [selectedId]);

  const selected = items?.find((i) => i.deployment.id === selectedId) ?? null;
  const name = selected ? describeInstrument(selected.deployment.instrument, "this instrument") : "";

  async function send(action: SignalAction) {
    if (!selected) return;
    setBusy(true);
    try {
      const sent = await submitSignal(selected.deployment.id, { action, ...(note.trim() ? { note: note.trim() } : {}), ...(atIso ? { at: atIso } : {}) });
      setSentWaiting(waitingLine(sent));
      setPending(null);
      setNote("");
      setAt("");
      setToast({ message: "Signal sent.", tone: "success" });
      setRetry((n) => n + 1);
    } catch (err) {
      setPending(null);
      setToast({ message: errorMessage(err), tone: "error" });
    } finally {
      setBusy(false);
    }
  }

  const setWebhook = (enabled: boolean) =>
    setItems((list) => list && list.map((i) => (i.deployment.id === selectedId ? { ...i, deployment: { ...i.deployment, signal_webhook_enabled: enabled } } : i)));

  async function rotate() {
    if (!selected) return;
    setBusy(true);
    try {
      setToken(await rotateSignalToken(selected.deployment.id));
      setWebhook(true);
    } catch (err) {
      setToast({ message: errorMessage(err), tone: "error" });
    } finally {
      setBusy(false);
    }
  }

  async function revoke() {
    if (!selected) return;
    setBusy(true);
    try {
      await revokeSignalToken(selected.deployment.id);
      setToken(null);
      setWebhook(false);
      setRevoking(false);
      setToast({ message: "Webhook token revoked.", tone: "success" });
    } catch (err) {
      setRevoking(false);
      setToast({ message: errorMessage(err), tone: "error" });
    } finally {
      setBusy(false);
    }
  }

  async function copy(text: string, what: string) {
    try {
      await navigator.clipboard.writeText(text);
      setToast({ message: `${what} copied.`, tone: "success" });
    } catch {
      setToast({ message: "Could not copy. Select the text and copy it by hand.", tone: "error" });
    }
  }

  const atIso = signalAtIso(at);
  const enabled = selected?.deployment.signal_webhook_enabled === true;
  const confirm = pending ? signalConfirm(pending, name) : null;

  return (
    <div className="signals-page">
      <div className="deployment-page-head">
        <div>
          <div className="ui-heading-row"><h2>Signals</h2><HelpTip label="Signals">Send entries and exits from outside the strategy rules, or let a tool call the webhook. Paper trades only.</HelpTip></div>
        </div>
        <Badge variant="paper">PAPER</Badge>
      </div>

      {error !== "" && <Banner tone="danger" text={error} action={{ label: "Retry", onClick: () => setRetry((n) => n + 1) }} />}
      {error === "" && items === null && <p className="ui-field-hint" role="status">Loading deployments...</p>}
      {items !== null && items.length === 0 && (
        <EmptyState message="No outside-signal deployment yet. Create one in Deployments and choose Outside signals."
          action={onOpen ? { label: "Open Deployments", onClick: () => onOpen("deployments") } : undefined} />
      )}

      {items !== null && items.length > 0 && selected && (
        <>
          <SelectField label="Deployment" value={selectedId} onValueChange={setSelectedId} options={items.map((i) => ({ value: i.deployment.id, label: i.label }))} />
          <section className="ui-card" aria-label="Send a signal">
            <div className="ui-heading-row"><h3>Send a signal</h3><HelpTip label="How signals are used"><span className="ui-help-para">{RULES_NOTE}</span><span className="ui-help-para">{TIMING_NOTE}</span></HelpTip></div>
            {isIndexDeployment(selected.deployment) && <InlineNote tone="warn" text={INDEX_HINT} />}
            <FormField label="Note (optional)" value={note} onValueChange={setNote} maxLength={200} hint="Shown in the signals table." />
            <FormField label="Signal time (IST, optional)" type="datetime-local" value={at} onValueChange={setAt}
              hint="Leave empty to send now. Pick a time inside the replayed history to test a deployment that has no live bars."
              error={at !== "" && atIso === null ? "Enter a date and time." : undefined} />
            <div className="connections-actions">
              {SIGNAL_ACTIONS.map((a) => (
                <Button key={a.action} variant={a.action === "EXIT" ? "secondary" : "primary"} onClick={() => setPending(a.action)} disabled={busy || (at !== "" && atIso === null)}>{a.label}</Button>
              ))}
            </div>
            {sentWaiting && <InlineNote text={`Sent. ${sentWaiting}`} />}
          </section>

          <section className="rates-block" aria-label="Signals received">
            <div className="deployment-page-head">
              <h3>Signals received</h3>
              <Button onClick={() => setRetry((n) => n + 1)}>Refresh</Button>
            </div>
            <DataTable label="Outside signals" rows={signals ?? []} rowKey={(s: PaperSignal) => s.id} loading={signals === null && signalsError === ""} dense
              error={signalsError || undefined} onRetry={() => setRetry((n) => n + 1)} emptyMessage="No signals yet." columns={[
                { key: "time", label: "Received IST", render: (s) => formatAsOf(s.received_at) },
                { key: "source", label: "Source", render: (s) => enumLabel(s.source) },
                { key: "action", label: "Action", render: (s) => enumLabel(s.action) },
                { key: "status", label: "Status", render: (s) => <Badge variant={statusBadge(s.status)}>{enumLabel(s.status)}</Badge> },
                { key: "reason", label: "Reason", render: (s) => {
                  const waiting = waitingLine(s);
                  return waiting ? <>{s.status_reason}<span className="ui-field-hint" style={{ display: "block" }}>{waiting}</span></> : s.status_reason;
                } },
                { key: "bar", optional: true, label: "Bar IST", render: (s) => (s.bar_ts ? formatAsOf(s.bar_ts) : "--") },
                { key: "note", label: "Note", render: (s) => s.note },
              ]} />
          </section>

          <section className="ui-card" aria-label="Webhook">
            <div className="deployment-page-head">
              <h3>Webhook</h3>
              <Badge variant="status">{enabled ? "Token active" : "No token"}</Badge>
            </div>
            <p className="ui-field-hint">An outside tool posts JSON with the token to the webhook URL. The token is the only credential, so keep it private. Rotating makes the old token stop working.</p>
            <div className="connections-actions">
              <Button onClick={() => void rotate()} disabled={busy}>{enabled ? "Rotate token" : "Create token"}</Button>
              <Button variant="danger" onClick={() => setRevoking(true)} disabled={busy || !enabled}>Revoke token</Button>
            </div>
            {token && (
              <div className="signals-token" role="group" aria-label="New webhook token">
                <Banner tone="warn" text="Copy it now; it is not shown again." />
                <label className="ui-field-hint" htmlFor="webhook-url">Webhook URL (POST)</label>
                <code id="webhook-url">{webhookUrl(window.location.origin, token.webhook_path)}</code>
                <label className="ui-field-hint" htmlFor="webhook-token">Token</label>
                <code id="webhook-token">{token.token}</code>
                <label className="ui-field-hint" htmlFor="webhook-body">Request body</label>
                <pre id="webhook-body" className="conn-diagnostics">{webhookBodyText(token)}</pre>
                <div className="connections-actions">
                  <Button onClick={() => void copy(token.token, "Token")}>Copy token</Button>
                  <Button onClick={() => void copy(webhookBodyText(token), "Request body")}>Copy body</Button>
                  <Button variant="ghost" onClick={() => setToken(null)}>Done, I copied it</Button>
                </div>
              </div>
            )}
          </section>
        </>
      )}

      <ConfirmDialog open={pending !== null} title={confirm?.title ?? ""} consequence={confirm?.consequence ?? ""} destructive={false} confirmLabel="Send signal"
        busy={busy} onClose={() => setPending(null)} onConfirm={() => pending && void send(pending)} />
      <ConfirmDialog open={revoking} title="Revoke the webhook token?" consequence="Tools using this token stop working at once. You can create a new token later."
        confirmLabel="Revoke" busy={busy} onClose={() => setRevoking(false)} onConfirm={() => void revoke()} />
      {toast && <Toast message={toast.message} tone={toast.tone} onDismiss={() => setToast(null)} />}
    </div>
  );
}
