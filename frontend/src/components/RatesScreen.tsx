import { useCallback, useEffect, useState } from "react";
import { errorMessage } from "../api/client";
import {
  activateRateSet, createRateSet, deleteRateSet, getRatesFull, listRateSets, updateRateSet, switchToBuiltinRates,
  type RateField, type RateSet, type RatesFull,
} from "../api/rates";
import { todayIst } from "../lib/chain";
import { enumLabel, formatIstDate } from "../lib/format";
import {
  DEFAULT_MARGIN, MARGIN_KEY, canEdit, fieldPath, formFromValues, formProblems, groupFields, inForceBanner, marginChanged,
  percentHint, valuesFromForm, type RateForm,
} from "../lib/rates";
import { ownerGate } from "../lib/shell";
import { Badge } from "./ui/Badge";
import { Banner } from "./ui/Banner";
import { Button } from "./ui/Button";
import { ConfirmDialog } from "./ui/ConfirmDialog";
import { DataTable } from "./ui/DataTable";
import { Drawer } from "./ui/Drawer";
import { FormField } from "./ui/FormField";
import { Toast } from "./ui/Toast";
import { HelpTip } from "./ui/HelpTip";
import { InlineNote } from "./ui/InlineNote";

type Editing = { kind: "new" } | { kind: "edit"; set: RateSet } | null;

interface Props {
  role: string | null;
  /** Called after the rates in force change, so the shell banner refreshes. */
  onChanged?: () => void;
}

function RateSetForm({ full, initial, meta, onSave, onCancel }: {
  full: RatesFull;
  initial: RateForm;
  meta: { label: string; asOf: string; note: string };
  onSave: (body: { label: string; rates_as_of: string; note: string; values: ReturnType<typeof valuesFromForm> }) => Promise<void>;
  onCancel: () => void;
}) {
  const [form, setForm] = useState(initial);
  const [label, setLabel] = useState(meta.label);
  const [asOf, setAsOf] = useState(meta.asOf);
  const [note, setNote] = useState(meta.note);
  const [shown, setShown] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const base = formFromValues(full.builtin_values, full.fields);
  const problems = formProblems(form, full.fields);
  const headProblem = label.trim() === "" ? "Enter a label." : /^\d{4}-\d{2}-\d{2}$/.test(asOf) ? "" : "Enter the as-of date.";

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setShown(true);
    if (Object.keys(problems).length > 0 || headProblem) return;
    setBusy(true);
    setError("");
    try {
      await onSave({ label: label.trim(), rates_as_of: asOf, note: note.trim(), values: valuesFromForm(form, full.builtin_values, full.fields) });
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  const setMargin = (index: number, patch: Partial<{ name: string; value: string }>) =>
    setForm({ ...form, margin: form.margin.map((row, i) => (i === index ? { ...row, ...patch } : row)) });

  return (
    <form className="rates-form" onSubmit={(e) => void submit(e)} aria-label="Rate set">
      <FormField label="Label" value={label} onValueChange={setLabel} disabled={busy} error={shown && label.trim() === "" ? headProblem : undefined} />
      <FormField label="Rates as of" type="date" value={asOf} onValueChange={setAsOf} disabled={busy} error={shown && label.trim() !== "" ? headProblem || undefined : undefined} />
      <FormField label="Note" value={note} onValueChange={setNote} disabled={busy} hint="Optional" />
      {groupFields(full.fields).map((group) => (
        <fieldset key={group.group} className="rates-group">
          <legend>{group.title}</legend>
          {group.group === "margin" ? (
            <div className="rates-margin" role="group" aria-label="Margin per underlying">
              {form.margin.map((row, index) => (
                <div key={index} className="rates-margin-row">
                  <FormField label={`Underlying ${index + 1}`} value={row.name} disabled={busy || row.name === DEFAULT_MARGIN}
                    onValueChange={(v) => setMargin(index, { name: v.toUpperCase() })} />
                  <FormField label={`Fraction ${row.name || index + 1}`} value={row.value} disabled={busy} onValueChange={(v) => setMargin(index, { value: v })}
                    hint={percentHint(row.value)} error={shown ? problems[`margin.${index}`] : undefined} />
                  {row.name !== DEFAULT_MARGIN && (
                    <Button variant="ghost" disabled={busy} aria-label={`Remove ${row.name || "row"}`} onClick={() => setForm({ ...form, margin: form.margin.filter((_, i) => i !== index) })}>Remove</Button>
                  )}
                </div>
              ))}
              {shown && problems.margin && <p className="ui-field-error" role="alert">{problems.margin}</p>}
              <Button disabled={busy} onClick={() => setForm({ ...form, margin: [...form.margin, { name: "", value: "" }] })}>Add underlying</Button>
              {marginChanged(form.margin, base.margin) && <Badge variant="review">Changed from built-in</Badge>}
            </div>
          ) : (
            group.fields.map((field) => {
              const path = fieldPath(field);
              const value = form.flat[path] ?? "";
              const changed = value.trim() !== (base.flat[path] ?? "");
              const hint = [field.kind === "fraction" ? percentHint(value) : "", changed ? `Changed (built-in ${base.flat[path]})` : ""].filter(Boolean).join(" · ");
              return <FormField key={path} label={field.label} value={value} disabled={busy} hint={hint || undefined}
                error={shown ? problems[path] : undefined} onValueChange={(v) => setForm({ ...form, flat: { ...form.flat, [path]: v } })} />;
            })
          )}
        </fieldset>
      ))}
      {error && <Banner tone="danger" text={error} />}
      <div className="ui-dialog-actions">
        <Button onClick={onCancel} disabled={busy}>Cancel</Button>
        <Button variant="primary" type="submit" busy={busy} busyLabel="Saving...">Save draft</Button>
      </div>
    </form>
  );
}

/** Charges and margin (B-21): the rates in force, owner-managed rate sets, history. */
export function RatesScreen({ role, onChanged }: Props) {
  const gate = ownerGate(role);
  const [full, setFull] = useState<RatesFull | null>(null);
  const [sets, setSets] = useState<RateSet[] | null>(null);
  const [error, setError] = useState("");
  const [editing, setEditing] = useState<Editing>(null);
  const [activating, setActivating] = useState<RateSet | null>(null);
  const [checked, setChecked] = useState(false);
  const [deleting, setDeleting] = useState<RateSet | null>(null);
  const [builtinAsk, setBuiltinAsk] = useState(false);
  const [busy, setBusy] = useState(false);
  const [toast, setToast] = useState<{ message: string; tone: "success" | "error" } | null>(null);

  const load = useCallback(async () => {
    setError("");
    try {
      const [rates, list] = await Promise.all([getRatesFull(), listRateSets()]);
      setFull(rates);
      setSets(list.items);
    } catch (err) {
      setError(errorMessage(err));
    }
  }, []);

  useEffect(() => { void load(); }, [load]);

  async function run(action: () => Promise<unknown>, done: string, close: () => void) {
    setBusy(true);
    try {
      await action();
      close();
      setToast({ message: done, tone: "success" });
      await load();
      onChanged?.();
    } catch (err) {
      setToast({ message: errorMessage(err), tone: "error" });
    } finally {
      setBusy(false);
    }
  }

  const banner = full ? inForceBanner(full) : null;
  const current = full ? formFromValues(full.values, full.fields) : null;
  const builtin = full ? formFromValues(full.builtin_values, full.fields) : null;
  const ownerHint = gate.hint !== null ? <span className="ui-field-hint">{gate.hint}</span> : null;

  return (
    <div className="rates-page">
      <div className="deployment-page-head">
        <div>
          <div className="ui-heading-row"><h2>Charges and margin</h2><HelpTip label="Charges and margin">Brokerage, taxes, exchange fees and margin used by backtests and paper fills. Only the owner can change them.</HelpTip></div>
        </div>
        <div className="connections-actions">
          <Button variant="primary" onClick={() => setEditing({ kind: "new" })} disabled={gate.disabled || full === null} title={gate.hint ?? undefined}>New rate set</Button>
          <Button onClick={() => setBuiltinAsk(true)} disabled={gate.disabled || full === null || full.rate_set === null} title={gate.hint ?? undefined}>Use built-in rates</Button>
          {ownerHint}
        </div>
      </div>

      {error !== "" && <Banner tone="danger" text={error} action={{ label: "Retry", onClick: () => void load() }} />}
      {error === "" && full === null && <p className="ui-field-hint" role="status">Loading rates...</p>}

      {banner && full && (
        <InlineNote tone={banner.tone} text={`${banner.title}${banner.asOf ? ` · as of ${formatIstDate(banner.asOf)}` : ` · as of ${full.rates_as_of}`} · ${full.status === "REVIEWED" ? "REVIEWED" : "RATES TO REVIEW"}.`}
          help={<HelpTip label="Rates in force">{banner.text}</HelpTip>} />
      )}

      {full && current && builtin && groupFields(full.fields).map((group) => (
        <section key={group.group} className="rates-block">
          <h3>{group.title}</h3>
          {group.group === "margin" ? (
            <DataTable label="Margin in force" dense rows={current.margin} rowKey={(r) => r.name} emptyMessage="No margin rows." columns={[
              { key: "name", label: "Underlying", render: (r) => r.name },
              { key: "value", label: "Fraction", numeric: true, render: (r) => r.value },
              { key: "pct", label: "As percent", numeric: true, render: (r) => percentHint(r.value) },
            ]} />
          ) : (
            <DataTable label={`${group.title} rates in force`} dense rows={group.fields} rowKey={fieldPath} columns={[
              { key: "label", label: "Charge", render: (f: RateField) => f.label },
              { key: "value", label: "In force", numeric: true, render: (f) => current.flat[fieldPath(f)] },
              { key: "pct", label: "As percent", numeric: true, render: (f) => (f.kind === "fraction" ? percentHint(current.flat[fieldPath(f)] ?? "") : "") },
              { key: "builtin", label: "Built-in", numeric: true, render: (f) => {
                const same = current.flat[fieldPath(f)] === builtin.flat[fieldPath(f)];
                return same ? "same" : <Badge variant="review">{builtin.flat[fieldPath(f)]}</Badge>;
              } },
            ]} />
          )}
        </section>
      ))}

      <section className="rates-block">
        <h3>Rate set history</h3>
        <DataTable label="Rate sets" rows={sets ?? []} rowKey={(s) => s.id} loading={sets === null && error === ""} dense
          emptyMessage="No rate sets yet. The built-in placeholder rates are in force." columns={[
            { key: "version", label: "Version", render: (s: RateSet) => `v${s.version}` },
            { key: "label", label: "Label", render: (s) => s.label },
            { key: "status", label: "Status", render: (s) => <Badge variant={s.status === "ACTIVE" ? (s.reviewed ? "reviewed" : "review") : "status"}>{enumLabel(s.status)}{s.status === "ACTIVE" && !s.reviewed ? " · to review" : ""}</Badge> },
            { key: "asof", label: "As of", render: (s) => s.rates_as_of },
            { key: "activated", label: "Activated", render: (s) => (s.activated_at ? formatIstDate(s.activated_at) : "--") },
            { key: "actions", label: "Actions", render: (s) => (canEdit(s) ? (
              <span className="connections-actions">
                <Button onClick={() => setEditing({ kind: "edit", set: s })} disabled={gate.disabled} title={gate.hint ?? undefined}>Edit</Button>
                <Button onClick={() => { setChecked(false); setActivating(s); }} disabled={gate.disabled} title={gate.hint ?? undefined}>Activate</Button>
                <Button variant="danger" onClick={() => setDeleting(s)} disabled={gate.disabled} title={gate.hint ?? undefined}>Delete</Button>
              </span>
            ) : <span className="ui-field-hint">Read only</span>) },
          ]} />
      </section>

      <Drawer open={editing !== null && full !== null} title={editing?.kind === "edit" ? `Edit v${editing.set.version} draft` : "New rate set"} onClose={() => setEditing(null)}>
        {editing && full && current && (
          <RateSetForm key={editing.kind === "edit" ? editing.set.id : "new"} full={full}
            initial={editing.kind === "edit" ? mergeSet(editing.set, full) : current}
            meta={editing.kind === "edit" ? { label: editing.set.label, asOf: editing.set.rates_as_of, note: editing.set.note } : { label: "", asOf: todayIst(), note: "" }}
            onCancel={() => setEditing(null)}
            onSave={async (body) => {
              if (editing.kind === "edit") await updateRateSet(editing.set.id, body); else await createRateSet(body);
              setEditing(null);
              setToast({ message: "Draft saved. Activate it to apply the rates.", tone: "success" });
              await load();
            }} />
        )}
      </Drawer>

      <ConfirmDialog open={activating !== null} title={`Activate v${activating?.version ?? ""} ${activating?.label ?? ""}`.trim()} destructive={false}
        consequence="These rates apply to every user from the next fill. Stored results keep the rates they were made with." confirmLabel="Activate"
        busy={busy} confirmDisabled={false} onClose={() => setActivating(null)}
        onConfirm={() => activating && void run(() => activateRateSet(activating.id, checked), "Rate set activated.", () => setActivating(null))}>
        <label className="rates-check">
          <input type="checkbox" checked={checked} onChange={(e) => setChecked(e.target.checked)} /> I checked these against the exchange and broker schedules
        </label>
        {!checked && <p className="ui-field-hint">Leave this unticked to activate them still marked "to review".</p>}
      </ConfirmDialog>

      <ConfirmDialog open={deleting !== null} title="Delete draft" consequence={`Delete draft v${deleting?.version ?? ""} "${deleting?.label ?? ""}"? It is not in force.`}
        confirmLabel="Delete" busy={busy} onClose={() => setDeleting(null)}
        onConfirm={() => deleting && void run(() => deleteRateSet(deleting.id), "Draft deleted.", () => setDeleting(null))} />

      <ConfirmDialog open={builtinAsk} title="Use built-in rates" destructive={false} confirmLabel="Use built-in rates" busy={busy}
        consequence="The built-in placeholder rates apply to every user from the next fill. Stored results keep the rates they were made with."
        onClose={() => setBuiltinAsk(false)} onConfirm={() => void run(() => switchToBuiltinRates(), "Back on built-in rates.", () => setBuiltinAsk(false))} />

      {toast && <Toast message={toast.message} tone={toast.tone} onDismiss={() => setToast(null)} />}
    </div>
  );
}

/** A draft stores only what differs, so fill the rest from the built-in values. */
function mergeSet(set: RateSet, full: RatesFull): RateForm {
  const base = formFromValues(full.builtin_values, full.fields);
  const own = formFromValues(set.values, full.fields);
  const flat = { ...base.flat };
  for (const field of full.fields) {
    const path = fieldPath(field);
    if (field.kind !== "fraction_map" && own.flat[path] !== "") flat[path] = own.flat[path] ?? "";
  }
  return { flat, margin: MARGIN_KEY in set.values ? own.margin : base.margin };
}
