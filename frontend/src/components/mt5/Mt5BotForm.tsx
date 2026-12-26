import { useEffect, useMemo, useState } from "react";
import { errorMessage } from "../../api/client";
import { listStrategies, listVersions } from "../../api/strategies";
import type { StrategySummary, StrategyVersion } from "../../api/types";
import {
  createMt5Deployment, getMt5Watch, previewMt5Deployment,
  type Mt5Connection, type Mt5Deployment, type Mt5DeploymentPreview, type Mt5Timeframe,
} from "../../api/mt5";
import { TF_SECONDS } from "../../lib/mt5Chart";
import { bodyFromForm, EMPTY_FORM, MODE_TEXT, SOURCE_HINT, SOURCE_TEXT, type FormState } from "../../lib/mt5Bots";
import { Button } from "../ui/Button";
import { FormField } from "../ui/FormField";
import { HelpTip } from "../ui/HelpTip";
import { InlineNote } from "../ui/InlineNote";
import { SelectField } from "../ui/SelectField";
import { StepForm, StepSummary } from "../ui/StepForm";
import { forSide } from "../../lib/strategyMarket";

const TIMEFRAMES = Object.keys(TF_SECONDS) as Mt5Timeframe[];
const PREVIEW_DELAY_MS = 400;

interface Props {
  connection: Mt5Connection;
  /** A version to start from, for example from Strategy Studio. */
  initial?: Partial<FormState>;
  initialStrategyId?: string;
  onCreated: (bot: Mt5Deployment) => void;
  onCancel: () => void;
}

/** The create flow: choose a strategy version, a symbol, size, mode and limits; see the checks and the history needed. */
export function Mt5BotForm({ connection, initial, initialStrategyId = "", onCreated, onCancel }: Props) {
  const [form, setForm] = useState<FormState>({ ...EMPTY_FORM, ...initial });
  const [strategies, setStrategies] = useState<StrategySummary[]>([]);
  const [strategyId, setStrategyId] = useState(initialStrategyId);
  const [versions, setVersions] = useState<StrategyVersion[]>([]);
  const [watch, setWatch] = useState<string[]>([]);
  const [preview, setPreview] = useState<Mt5DeploymentPreview | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const set = <K extends keyof FormState>(key: K, value: FormState[K]) => setForm((prev) => ({ ...prev, [key]: value }));

  useEffect(() => {
    listStrategies().then((list) => setStrategies(forSide(list, "forex", initialStrategyId))).catch((err: unknown) => setError(errorMessage(err)));
    getMt5Watch(connection.id).then((w) => setWatch(w.symbols)).catch((err: unknown) => setError(errorMessage(err)));
  }, [connection.id, initialStrategyId]);

  useEffect(() => {
    if (strategyId === "") {
      setVersions([]);
      return;
    }
    listVersions(strategyId).then(setVersions).catch((err: unknown) => setError(errorMessage(err)));
  }, [strategyId]);

  const built = useMemo(() => bodyFromForm(form), [form]);
  const body = "body" in built ? built.body : null;
  const problem = "error" in built ? built.error : "";

  // The preview follows the form a moment after the last edit, so the checks and the history needed are always current.
  useEffect(() => {
    if (body === null) {
      setPreview(null);
      return;
    }
    let cancelled = false;
    const timer = window.setTimeout(() => {
      previewMt5Deployment(connection.id, body)
        .then((p) => !cancelled && setPreview(p))
        .catch((err: unknown) => !cancelled && setPreview({ ok: false, problem: errorMessage(err) }));
    }, PREVIEW_DELAY_MS);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [connection.id, body]);

  async function create() {
    if (body === null) return;
    setBusy(true);
    setError("");
    try {
      onCreated(await createMt5Deployment(connection.id, body));
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  const symbolOptions = [{ value: "", label: "Choose a symbol" }, ...watch.map((s) => ({ value: s }))];
  const strategyName = strategies.find((s) => s.id === strategyId)?.name ?? "";
  const version = versions.find((v) => v.id === form.versionId);
  const currency = connection.account?.currency ?? "account currency";
  const sizeText = form.sizingMethod === "fixed_lots" ? `${form.sizingValue} lots` : `${form.sizingValue}% of balance risked to the stop`;

  const pick = (
    <div className="mt5-form-grid">
      <SelectField label="Strategy" value={strategyId} onValueChange={(v) => { setStrategyId(v); set("versionId", ""); }}
        options={[{ value: "", label: "Choose a strategy" }, ...strategies.map((s) => ({ value: s.id, label: s.name }))]} />
      <SelectField label="Version" value={form.versionId} onValueChange={(v) => set("versionId", v)} disabled={strategyId === ""}
        options={[{ value: "", label: "Choose a version" }, ...versions.map((v) => ({ value: v.id, label: `Version ${v.version_int} (${v.dsl_schema_version})` }))]} />
      <SelectField label="Symbol" value={form.symbol} onValueChange={(v) => set("symbol", v)} options={symbolOptions}
        hint={watch.length === 0 ? "The watch list is empty. Add symbols on the Markets screen." : "Only symbols on the watch list, so that their price arrives."} />
      <SelectField label="Timeframe" value={form.timeframe} onValueChange={(v) => set("timeframe", v as Mt5Timeframe)} options={TIMEFRAMES.map((t) => ({ value: t }))} />
      <SelectField label="Entries come from" value={form.signalSource} onValueChange={(v) => set("signalSource", v as FormState["signalSource"])}
        options={(["rules", "external"] as const).map((s) => ({ value: s, label: SOURCE_TEXT[s] }))}
        hint={form.signalSource === "external" ? SOURCE_HINT : undefined} />
    </div>
  );
  const sizing = (
    <div className="mt5-form-grid">
      <SelectField label="Size" value={form.sizingMethod} onValueChange={(v) => set("sizingMethod", v as FormState["sizingMethod"])}
        options={[{ value: "fixed_lots", label: "Fixed lots" }, { value: "risk_percent", label: "Percent of balance risked to the stop" }]} />
      <FormField label={form.sizingMethod === "fixed_lots" ? "Lots" : "Percent of balance"} inputMode="decimal" value={form.sizingValue}
        onValueChange={(v) => set("sizingValue", v)}
        hint={form.sizingMethod === "risk_percent" ? "Lots follow from the stop distance and the symbol's tick value, rounded down to its step." : undefined} />
      <SelectField label="Mode" value={form.mode} onValueChange={(v) => set("mode", v as FormState["mode"])}
        options={(["approval", "auto"] as const).map((m) => ({ value: m, label: MODE_TEXT[m] }))} />
      <SelectField label="When stopped" value={form.onStop} onValueChange={(v) => set("onStop", v as FormState["onStop"])}
        options={[{ value: "keep", label: "Keep its positions open" }, { value: "close", label: "Close its positions" }]} />
    </div>
  );
  const limits = (
    <div className="mt5-form-grid">
      <FormField label="Open positions at most" inputMode="numeric" value={form.maxOpen} onValueChange={(v) => set("maxOpen", v)} />
      <FormField label="Trades per day at most" inputMode="numeric" value={form.maxTrades} onValueChange={(v) => set("maxTrades", v)} hint="UTC day. Empty: no limit." />
      <FormField label={`Daily loss limit (${currency})`} inputMode="decimal" value={form.lossLimit}
        onValueChange={(v) => set("lossLimit", v)} hint="Closed and open result of this bot today. Empty: none." />
      <FormField label="Name" value={form.label} maxLength={64} onValueChange={(v) => set("label", v)} hint="Optional." />
    </div>
  );
  const review = (
    <>
      <StepSummary items={[
        { label: "Strategy", value: version ? `${strategyName}, version ${version.version_int}` : "", missing: form.versionId === "" },
        { label: "Symbol and timeframe", value: `${form.symbol} · ${form.timeframe}`, missing: form.symbol === "" },
        { label: "Entries come from", value: SOURCE_TEXT[form.signalSource] },
        { label: "Size", value: sizeText, missing: form.sizingValue.trim() === "" },
        { label: "Mode", value: MODE_TEXT[form.mode] },
        { label: "When stopped", value: form.onStop === "close" ? "Close its positions" : "Keep its positions open" },
        { label: "Limits", value: [
          form.maxOpen.trim() !== "" ? `${form.maxOpen} open at most` : "",
          form.maxTrades.trim() !== "" ? `${form.maxTrades} trades a day` : "no daily trade limit",
          form.lossLimit.trim() !== "" ? `daily loss ${form.lossLimit} ${currency}` : "no daily loss limit",
        ].filter(Boolean).join(", ") },
        { label: "Name", value: form.label.trim() || "No name" },
      ]} />
      {problem !== "" && <p className="ui-field-hint">{problem}</p>}
      {preview !== null && !preview.ok && <InlineNote tone="danger" text={preview.problem ?? "This bot cannot be made."} />}
      {preview?.ok === true && (
        <div className="mt5-preview" aria-label="What this bot needs">
          <p>
            Starting loads about <strong>{preview.bars_needed}</strong> bars of history ({preview.history_days} days are requested to cover weekends).
            A bar is acted on only if it arrives within {preview.late_window_seconds} seconds of its close.
          </p>
          <p><strong>Every order meets these checks:</strong></p>
          <ul>{(preview.checks ?? []).map((c) => <li key={c.name}><code>{c.name}</code>: {c.text}</li>)}</ul>
          <ul>{(preview.bot_checks ?? []).map((c) => <li key={c}>{c}</li>)}</ul>
          <p className="ui-field-hint">Account type: {preview.margin_mode ?? "not reported yet"}. On a netting account only one running bot per symbol is allowed.</p>
        </div>
      )}
      {error !== "" && <InlineNote tone="danger" text={error} />}
      <div className="mt5-form-actions">
        <Button variant="primary" busy={busy} disabled={body === null || preview?.ok !== true} onClick={() => void create()}>Create bot</Button>
      </div>
    </>
  );

  return (
    <section className="mt5-bot-form" aria-label="New bot">
      <div className="ui-heading-row">
        <h3>New bot</h3>
        <HelpTip label="New bot">A bot runs a saved strategy version on closed bars of one symbol. Its orders go through the same checks as yours.</HelpTip>
      </div>
      <StepForm label="New bot" onCancel={onCancel} cancelDisabled={busy} steps={[
        { id: "pick", label: "Strategy and symbol", content: pick, complete: form.versionId !== "" && form.symbol !== "" },
        { id: "size", label: "Size and mode", content: sizing, complete: form.sizingValue.trim() !== "" },
        { id: "limits", label: "Limits and name", content: limits },
      ]} review={{ content: review }} />
    </section>
  );
}
