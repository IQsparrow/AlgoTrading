import { useEffect, useState } from "react";
import { errorMessage } from "../../api/client";
import { putMt5Risk, type Mt5Connection, type Mt5Risk, type Mt5RiskChange } from "../../api/mt5";
import { formatMoney } from "../../lib/format";
import { Badge } from "../ui/Badge";
import { accountKind } from "../../lib/mt5";
import { Banner } from "../ui/Banner";
import { Button } from "../ui/Button";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { FormField } from "../ui/FormField";

/**
 * The kill switch, always visible. Turning it on is one click: from then on the app refuses every new
 * opening order; closing, cancelling and changing stops still work. Turning it off asks first.
 */
export function Mt5KillSwitch({ connection, onChanged, compact = false }: { connection: Mt5Connection; onChanged: () => void; compact?: boolean }) {
  const on = connection.kill_switch === true;
  const [busy, setBusy] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const [error, setError] = useState("");

  async function set(next: boolean) {
    setBusy(true);
    setError("");
    try {
      await putMt5Risk(connection.id, { kill_switch: next });
      setConfirm(false);
      onChanged();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className={`mt5-kill${on ? " on" : ""}`} role="group" aria-label="Kill switch">
      <Button variant={on ? "danger" : "secondary"} aria-pressed={on} busy={busy} onClick={() => (on ? setConfirm(true) : void set(true))}
        aria-label={compact ? `${on ? "KILL SWITCH ON" : "Kill switch"} · MT5` : undefined}
        title={on ? "New orders are refused. Click to turn the kill switch off." : "Refuse every new opening order at once and cancel the resting orders this app placed"}>
        {on ? "KILL SWITCH ON" : "Kill switch"}{compact && <span className="kill-scope"> · MT5</span>}
      </Button>
      {!compact && <span className="ui-field-hint">{on ? "New orders are refused and the resting orders this app placed are cancelled. You can still close, cancel and change stops." : "Off"}</span>}
      {error !== "" && <span className="ui-field-error" role="alert">{error}</span>}
      <ConfirmDialog open={confirm} title="Turn the kill switch off?" destructive={false} confirmLabel="Turn off" busy={busy}
        consequence="New orders will be accepted again, subject to the risk limits." onConfirm={() => void set(false)} onClose={() => setConfirm(false)} />
    </div>
  );
}

interface Draft {
  maxLots: string;
  maxPositions: string;
  maxTotal: string;
  lossLimit: string;
  requireStop: boolean;
  symbols: string;
}

function draftOf(r: Mt5Risk): Draft {
  return {
    maxLots: r.max_lots_per_order,
    maxPositions: String(r.max_open_positions),
    maxTotal: r.max_total_lots,
    lossLimit: r.daily_loss_limit ?? "",
    requireStop: r.require_stop,
    symbols: r.allowed_symbols === null ? "" : r.allowed_symbols.join(", "),
  };
}

/** The limits in use, read only. They are changed in Settings > Risk limits. */
export function Mt5LimitsInUse({ risk, error }: { risk: Mt5Risk | null; error: string }) {
  return (
    <p className="mt5-limits-line ui-field-hint" role="status">
      {error !== "" ? `Could not read the risk limits: ${error}` : risk === null ? "Reading the risk limits..." : (
        <>
          Limits in use: up to {risk.max_lots_per_order} lots an order, {risk.max_open_positions} open positions, {risk.max_total_lots} lots in all
          {risk.effective_daily_loss_limit !== null ? `, daily loss ${risk.effective_daily_loss_limit}` : ""}{risk.require_stop ? ", a stop is required" : ""}.{" "}
        </>
      )}
      <a href="#/forex/settings/risk">Change them in Settings</a>
    </p>
  );
}

/** The risk settings that the app enforces on every order. The bridge has hard limits of its own that this cannot raise. */
export function Mt5RiskPanel({ connection, risk, error, save }: {
  connection: Mt5Connection; risk: Mt5Risk | null; error: string; save: (change: Mt5RiskChange) => Promise<Mt5Risk | null>;
}) {
  const [draft, setDraft] = useState<Draft | null>(null);
  const [problem, setProblem] = useState("");
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);
  useEffect(() => setDraft(risk ? draftOf(risk) : null), [risk]);
  const set = (patch: Partial<Draft>) => {
    setSaved(false);
    setDraft((d) => (d ? { ...d, ...patch } : d));
  };
  const currency = connection.account?.currency ?? "";
  const bridge = connection.bridge_trading;

  async function submit() {
    if (!draft) return;
    const positions = Number(draft.maxPositions);
    if (!Number.isInteger(positions) || positions < 1) {
      setProblem("Open positions must be a whole number of at least 1.");
      return;
    }
    setProblem("");
    setBusy(true);
    const names = draft.symbols.split(/[,\n]/).map((n) => n.trim()).filter((n) => n !== "");
    const done = await save({
      max_lots_per_order: draft.maxLots.trim(),
      max_open_positions: positions,
      max_total_lots: draft.maxTotal.trim(),
      daily_loss_limit: draft.lossLimit.trim() === "" ? null : draft.lossLimit.trim(),
      require_stop: draft.requireStop,
      allowed_symbols: names.length === 0 ? null : names,
    });
    setBusy(false);
    setSaved(done !== null);
  }

  return (
    <section className="ui-card mt5-risk" aria-label="Risk settings">
      <h3>Risk settings <Badge variant={accountKind(connection.is_demo).variant}>{accountKind(connection.is_demo).text}</Badge></h3>
      <p className="ui-field-hint">The app checks every order against these before it is queued. The bridge also has hard limits of its own{bridge ? ` (${bridge.max_lots_per_order} lots per order, ${bridge.max_open_positions} open)` : ""} that cannot be raised from here.</p>
      {error !== "" && <Banner tone="danger" text={error} />}
      {problem !== "" && <Banner tone="warn" text={problem} />}
      {draft === null ? <p className="ui-field-hint" role="status">Loading the risk settings...</p> : (
        <form className="mt5-risk-form" onSubmit={(e) => { e.preventDefault(); void submit(); }} noValidate>
          <FormField label="Largest lots per order" value={draft.maxLots} onValueChange={(v) => set({ maxLots: v })} inputMode="decimal" />
          <FormField label="Largest open positions and orders" value={draft.maxPositions} onValueChange={(v) => set({ maxPositions: v })} inputMode="numeric" />
          <FormField label="Largest total lots" value={draft.maxTotal} onValueChange={(v) => set({ maxTotal: v })} inputMode="decimal" />
          <FormField label={`Daily loss limit (${currency})`} value={draft.lossLimit} onValueChange={(v) => set({ lossLimit: v })} inputMode="decimal"
            hint={risk ? `Blank = ${risk.defaults.daily_loss_percent}% of the day's starting balance (now ${risk.effective_daily_loss_limit ?? "--"} ${currency})` : undefined} />
          <FormField label="Allowed symbols" value={draft.symbols} onValueChange={(v) => set({ symbols: v })}
            hint="Comma separated. Blank = the watch list." />
          <label className="mt5-check"><input type="checkbox" checked={draft.requireStop} onChange={(e) => set({ requireStop: e.target.checked })} /> Require a stop loss on every order</label>
          <Button type="submit" variant="primary" busy={busy} busyLabel="Saving...">Save risk settings</Button>
          {saved && <span className="ui-field-hint" role="status">Saved.</span>}
        </form>
      )}
      {risk && (
        <dl className="mt5-ticket-numbers" aria-label="Today">
          <div><dt>Day's starting balance</dt><dd>{risk.day_start_balance === null ? "--" : `${formatMoney(risk.day_start_balance, 2)} ${currency}`}</dd></div>
          <div><dt>Down today</dt><dd>{risk.loss_today === null ? "--" : `${formatMoney(risk.loss_today, 2)} ${currency}`}</dd></div>
        </dl>
      )}
    </section>
  );
}
