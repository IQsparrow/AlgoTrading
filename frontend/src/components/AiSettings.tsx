import { useCallback, useEffect, useState } from "react";
import { errorMessage } from "../api/client";
import {
  createAiConnection, deleteAiConnection, getAiUsage, listAiConnections, listAiProviders, updateAiConnection,
  type AiConnection, type AiProvider, type AiProviders, type AiUsage,
} from "../api/ai";
import { USE_CASE_LABELS, aiBody, aiFormProblems, formatTokens, modelFor, usageShare, usageSummary } from "../lib/ai";
import { Badge } from "./ui/Badge";
import { Banner } from "./ui/Banner";
import { Button } from "./ui/Button";
import { ConfirmDialog } from "./ui/ConfirmDialog";
import { Drawer } from "./ui/Drawer";
import { EmptyState } from "./ui/EmptyState";
import { FormField } from "./ui/FormField";
import { KpiCard } from "./ui/KpiCard";
import { SelectField } from "./ui/SelectField";
import { Toast } from "./ui/Toast";
import { HelpTip } from "./ui/HelpTip";

type Editing = { kind: "add" } | { kind: "edit"; connection: AiConnection } | null;

function ConnectionForm({ providers, connection, onSave, onCancel }: {
  providers: AiProviders;
  connection: AiConnection | null;
  onSave: (providerId: string, label: string, body: ReturnType<typeof aiBody>) => Promise<void>;
  onCancel: () => void;
}) {
  const [providerId, setProviderId] = useState(connection?.provider_id ?? providers.items[0]?.id ?? "");
  const provider: AiProvider | undefined = providers.items.find((p) => p.id === providerId);
  const [label, setLabel] = useState(connection?.label ?? "");
  const [budget, setBudget] = useState(String(connection?.config.monthly_token_budget ?? providers.default_monthly_token_budget));
  const [models, setModels] = useState<Record<string, string>>(() =>
    Object.fromEntries(providers.use_cases.map((u) => [u, typeof connection?.config[`model_${u}`] === "string" ? String(connection?.config[`model_${u}`]) : ""])));
  const [secrets, setSecrets] = useState<Record<string, string>>({});
  const [shown, setShown] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  if (!provider) return <p className="ui-field-hint">No AI provider is available.</p>;
  const input = { label, budget, secrets, models };
  const problems = aiFormProblems(provider, input, connection !== null);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setShown(true);
    if (!provider || Object.keys(problems).length > 0) return;
    setBusy(true);
    setError("");
    try {
      await onSave(provider.id, label.trim(), aiBody(provider, input));
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="ai-panel" onSubmit={(e) => void submit(e)} aria-label="AI provider">
      {connection === null && (
        <SelectField label="Provider" value={providerId} onValueChange={setProviderId} disabled={busy}
          options={providers.items.map((p) => ({ value: p.id, label: p.name }))} />
      )}
      {provider.notes !== "" && <p className="ui-field-hint">{provider.notes}</p>}
      {provider.docs_url && <p className="ui-field-hint"><a href={provider.docs_url} target="_blank" rel="noopener noreferrer">{provider.name} documentation</a></p>}
      <FormField label="Label" value={label} onValueChange={setLabel} disabled={busy} error={shown ? problems.label : undefined} />
      {provider.fields.map((field) => {
        const saved = field.secret && (connection?.secrets_set.includes(field.name) ?? false);
        const name = `${field.label}${field.required ? " *" : ""}`;
        const common = { label: name, hint: field.help || undefined, disabled: busy, error: shown ? problems[field.name] : undefined } as const;
        const change = (v: string) => setSecrets({ ...secrets, [field.name]: v });
        if (field.choices && field.choices.length > 0) {
          return <SelectField key={field.name} {...common} value={secrets[field.name] ?? ""} onValueChange={change}
            options={[{ value: "", label: "Select..." }, ...field.choices.map((c) => ({ value: c }))]} />;
        }
        return field.secret
          ? <FormField key={field.name} {...common} secret saved={saved} onValueChange={change} />
          : <FormField key={field.name} {...common} value={secrets[field.name] ?? ""} onValueChange={change} autoComplete="off" />;
      })}
      {providers.use_cases.map((useCase) => (
        <SelectField key={useCase} label={USE_CASE_LABELS[useCase] ?? useCase} value={models[useCase] ?? ""} disabled={busy}
          onValueChange={(v) => setModels({ ...models, [useCase]: v })}
          options={[{ value: "", label: `Provider default (${provider.default_model})` }, ...provider.models.map((m) => ({ value: m.id, label: `${m.label} · ${m.tier}` }))]} />
      ))}
      <FormField label="Monthly token budget" value={budget} onValueChange={setBudget} disabled={busy} inputMode="numeric" error={shown ? problems.budget : undefined}
        hint="Calls stop when the month's tokens reach this." />
      {error && <Banner tone="danger" text={error} />}
      <div className="ui-dialog-actions">
        <Button onClick={onCancel} disabled={busy}>Cancel</Button>
        <Button variant="primary" type="submit" busy={busy} busyLabel="Saving...">Save</Button>
      </div>
    </form>
  );
}

/** Settings → AI (B-23): provider connections, models per use, monthly budget and usage. The key is write-only. */
export function AiSettings() {
  const [providers, setProviders] = useState<AiProviders | null>(null);
  const [connections, setConnections] = useState<AiConnection[] | null>(null);
  const [usage, setUsage] = useState<AiUsage | null>(null);
  const [error, setError] = useState("");
  const [editing, setEditing] = useState<Editing>(null);
  const [deleting, setDeleting] = useState<AiConnection | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [toast, setToast] = useState<{ message: string; tone: "success" | "error" } | null>(null);

  const load = useCallback(async () => {
    setError("");
    try {
      const [p, c, u] = await Promise.all([listAiProviders(), listAiConnections(), getAiUsage()]);
      setProviders(p);
      setConnections(c.items);
      setUsage(u);
    } catch (err) {
      setError(errorMessage(err));
    }
  }, []);

  useEffect(() => { void load(); }, [load]);

  async function act(id: string, action: () => Promise<unknown>, done: string) {
    setBusyId(id);
    try {
      await action();
      setToast({ message: done, tone: "success" });
      await load();
    } catch (err) {
      setToast({ message: errorMessage(err), tone: "error" });
    } finally {
      setBusyId(null);
    }
  }

  const high = usage ? usageShare(usage) >= 80 : false;

  return (
    <div className="ai-page">
      <div className="deployment-page-head">
        <div>
          <div className="ui-heading-row"><h2>AI assistant</h2><HelpTip label="AI assistant">Optional. AI drafts a strategy or comments on a backtest; it never saves, trades or bypasses the risk engine. Your key is saved encrypted and never shown again.</HelpTip></div>
        </div>
        <Button variant="primary" onClick={() => setEditing({ kind: "add" })} disabled={providers === null}>Add AI provider</Button>
      </div>

      {error !== "" && <Banner tone="danger" text={error} action={{ label: "Retry", onClick: () => void load() }} />}
      {error === "" && connections === null && <p className="ui-field-hint" role="status">Loading AI settings...</p>}

      {usage && (
        <section className="ui-card" aria-label="Token usage">
          <div className="deployment-page-head">
            <h3>Usage this month</h3>
            {!usage.configured && <Badge variant="status">Not configured</Badge>}
          </div>
          <div className="ai-usage-bar" role="progressbar" aria-label="Monthly token budget used" aria-valuemin={0} aria-valuemax={100} aria-valuenow={usageShare(usage)} data-high={high}>
            <span style={{ width: `${usageShare(usage)}%` }} />
          </div>
          <p className="ui-field-hint">{usageSummary(usage)}</p>
          <div className="ui-kpi-grid">
            <KpiCard label="Input tokens" value={formatTokens(usage.input_tokens)} context="sent to the provider" />
            <KpiCard label="Output tokens" value={formatTokens(usage.output_tokens)} context="received" />
          </div>
        </section>
      )}

      {connections !== null && connections.length === 0 && (
        <EmptyState message="No AI provider yet. Add one to draft strategies and explain backtests." action={providers ? { label: "Add AI provider", onClick: () => setEditing({ kind: "add" }) } : undefined} />
      )}
      <ul className="conn-list">
        {(connections ?? []).map((c) => {
          const provider = providers?.items.find((p) => p.id === c.provider_id);
          const busy = busyId === c.id;
          return (
            <li key={c.id} className="ui-card conn-card">
              <div className="deployment-page-head">
                <h3>{c.label} <span className="ui-field-hint">{c.provider_name}</span> {c.is_default && <Badge variant="ai">Default</Badge>}</h3>
                <div className="connections-actions">
                  {!c.is_default && <Button onClick={() => void act(c.id, () => updateAiConnection(c.id, { is_default: true }), "Default provider changed.")} disabled={busy}>Make default</Button>}
                  <Button onClick={() => setEditing({ kind: "edit", connection: c })} disabled={busy}>Edit</Button>
                  <Button variant="danger" onClick={() => setDeleting(c)} disabled={busy}>Delete</Button>
                </div>
              </div>
              <dl className="live-status">
                {(providers?.use_cases ?? []).map((u) => (
                  <div key={u} className="ai-row"><dt>{USE_CASE_LABELS[u] ?? u}</dt><dd>{modelFor(c, provider, u)}</dd></div>
                ))}
                <div className="ai-row"><dt>Monthly token budget</dt><dd>{formatTokens(Number(c.config.monthly_token_budget ?? providers?.default_monthly_token_budget ?? 0))}</dd></div>
              </dl>
              {c.secrets_readable
                ? <p className="ui-field-hint">{c.secrets_set.length > 0 ? `Saved keys: ${c.secrets_set.join(", ")}.` : "No key saved."}</p>
                : <Banner tone="danger" text="Saved keys cannot be read; enter them again." />}
            </li>
          );
        })}
      </ul>

      <Drawer open={editing !== null && providers !== null} title={editing?.kind === "edit" ? `Edit ${editing.connection.label}` : "Add AI provider"} onClose={() => setEditing(null)}>
        {editing && providers && (
          <ConnectionForm key={editing.kind === "edit" ? editing.connection.id : "add"} providers={providers}
            connection={editing.kind === "edit" ? editing.connection : null} onCancel={() => setEditing(null)}
            onSave={async (providerId, label, body) => {
              if (editing.kind === "edit") {
                await updateAiConnection(editing.connection.id, { label, config: body.config, ...(Object.keys(body.secrets).length > 0 ? { secrets: body.secrets } : {}) });
              } else {
                await createAiConnection({ provider_id: providerId, label, ...body });
              }
              setEditing(null);
              setToast({ message: "AI provider saved.", tone: "success" });
              await load();
            }} />
        )}
      </Drawer>
      <ConfirmDialog open={deleting !== null} title="Delete AI provider" confirmLabel="Delete" busy={deleting !== null && busyId === deleting.id}
        consequence={`Delete "${deleting?.label ?? ""}"? Its saved key is removed and AI features stop until you add another.`}
        onClose={() => setDeleting(null)} onConfirm={() => deleting && void act(deleting.id, async () => { await deleteAiConnection(deleting.id); setDeleting(null); }, "AI provider deleted.")} />
      {toast && <Toast message={toast.message} tone={toast.tone} onDismiss={() => setToast(null)} />}
    </div>
  );
}
