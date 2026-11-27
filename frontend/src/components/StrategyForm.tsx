import { useEffect, useState } from "react";
import type { StrategyDsl, ValidationIssue } from "../api/types";
import { TIMEFRAMES } from "../api/types";
import {
  addOptionSelector,
  addRule,
  atrTrailingAvailable,
  fieldId,
  issuesFor,
  pathOf,
  removeOptionSelector,
  removeRule,
  rulesView,
  MARKET_SESSIONS,
  marketSessionsOf,
  setExitTime,
  setIn,
  setMarketSessions,
  setPeriod,
  setRule,
  setRuleKind,
  setTrailing,
  trailingOf,
  type Section,
} from "../lib/strategyForm";
import { Badge } from "./ui/Badge";
import { Button } from "./ui/Button";
import { FormField } from "./ui/FormField";
import { SelectField } from "./ui/SelectField";

interface Props {
  dsl: StrategyDsl;
  issues: ValidationIssue[];
  onChange: (next: StrategyDsl) => void;
}

const SECTION_TITLES: Record<Section, string> = {
  entry: "Entry rules (long)",
  exit: "Exit rules (long)",
  short_entry: "Short entry rules",
  short_exit: "Short exit rules",
};

const COMPARE_OPS = [">", ">=", "<", "<=", "=="].map((value) => ({ value }));
const CROSS_OPS = [
  { value: "above", label: "crosses above" },
  { value: "below", label: "crosses below" },
];

function text(value: unknown): string {
  return value === undefined || value === null ? "" : String(value);
}

/** Commits a whole number on blur, so a half-typed value never reaches the JSON. */
function PeriodField({ id, label, value, error, onCommit }: {
  id: string; label: string; value: number | undefined; error?: string; onCommit: (n: number) => void;
}) {
  const [draft, setDraft] = useState(text(value));
  const [local, setLocal] = useState("");
  useEffect(() => setDraft(text(value)), [value]);
  return (
    <FormField
      id={id}
      label={label}
      value={draft}
      error={error ?? local}
      onValueChange={setDraft}
      inputMode="numeric"
      onBlur={() => {
        if (/^\d+$/.test(draft.trim()) && Number(draft) >= 1) {
          setLocal("");
          onCommit(Number(draft));
        } else {
          setLocal("Enter a whole number of 1 or more.");
        }
      }}
    />
  );
}

/** The strategy as a form. Every edit rewrites the DSL; the JSON editor shows the same document. */
export function StrategyForm({ dsl, issues, onChange }: Props) {
  const err = (path: string) => issuesFor(issues, path).join(" ") || undefined;
  const id = (path: string) => fieldId(path);
  const trailing = trailingOf(dsl);
  const atrOk = atrTrailingAvailable(dsl);
  const target = dsl.risk.target;
  const sessions = marketSessionsOf(dsl);

  const rules = (section: Section) => {
    const view = rulesView(dsl, section);
    if (view === null) {
      return null;
    }
    return (
      <section className="studio-section" key={section} aria-label={SECTION_TITLES[section]}>
        <h3>{SECTION_TITLES[section]}</h3>
        <SelectField
          id={id(pathOf(section, "op"))}
          label="Match"
          value={view.op}
          options={[{ value: "AND", label: "All rules (AND)" }, { value: "OR", label: "Any rule (OR)" }]}
          onValueChange={(v) => onChange(setIn(dsl, [section, "op"], v))}
          error={err(pathOf(section, "op"))}
        />
        {view.rows.map((row) => {
          const base = pathOf(section, "conditions", row.index);
          return (
            <div className="studio-rule" key={row.index}>
              <FormField id={id(`${base}.left`)} label="Left" value={row.left} error={err(`${base}.left`)}
                onValueChange={(v) => onChange(setRule(dsl, section, row.index, { left: v }))} />
              <SelectField
                label="Rule"
                value={row.type === "compare" ? "compare" : "crossover"}
                options={[{ value: "compare", label: "compare" }, { value: "crossover", label: "crossover" }]}
                onValueChange={(v) => onChange(setRuleKind(dsl, section, row.index, v as "compare" | "crossover"))}
              />
              <SelectField id={id(`${base}.op`)} label="Operator" value={row.op}
                options={row.type === "compare" ? COMPARE_OPS : CROSS_OPS}
                error={err(`${base}.${row.type === "compare" ? "op" : "direction"}`)}
                onValueChange={(v) => onChange(setRule(dsl, section, row.index, { op: v }))} />
              <FormField id={id(`${base}.right`)} label="Right" value={row.right} error={err(`${base}.right`)}
                hint="A number or an indicator id"
                onValueChange={(v) => onChange(setRule(dsl, section, row.index, { right: v }))} />
              <Button variant="ghost" aria-label={`Remove ${SECTION_TITLES[section]} rule ${row.index + 1}`}
                disabled={view.rows.length + view.groups <= 1} onClick={() => onChange(removeRule(dsl, section, row.index))}>
                Remove
              </Button>
            </div>
          );
        })}
        {view.groups > 0 && <p className="ui-field-hint">{view.groups} nested group(s): edit them in the JSON tab.</p>}
        <Button onClick={() => onChange(addRule(dsl, section))}>Add rule</Button>
      </section>
    );
  };

  return (
    <div className="studio-form">
      <section className="studio-section" aria-label="Basics">
        <h3>Basics</h3>
        <FormField id={id("meta.name")} label="Name" value={dsl.meta.name} error={err("meta.name")}
          onValueChange={(v) => onChange(setIn(dsl, ["meta", "name"], v))} />
        <SelectField id={id("context.timeframe")} label="Timeframe" value={dsl.context.timeframe}
          options={TIMEFRAMES.map((value) => ({ value }))} error={err("context.timeframe")}
          onValueChange={(v) => onChange(setIn(dsl, ["context", "timeframe"], v))} />
        <div className="studio-pair">
          <FormField id={id("context.session_filter.start")} label="Entry session start" hint="HH:MM IST"
            value={dsl.context.session_filter?.start ?? ""} error={err("context.session_filter.start")}
            onValueChange={(v) => onChange(setIn(dsl, ["context", "session_filter"], { start: v, end: dsl.context.session_filter?.end ?? "15:15" }))} />
          <FormField id={id("context.session_filter.end")} label="Entry session end" hint="HH:MM IST"
            value={dsl.context.session_filter?.end ?? ""} error={err("context.session_filter.end")}
            onValueChange={(v) => onChange(setIn(dsl, ["context", "session_filter"], { start: dsl.context.session_filter?.start ?? "09:15", end: v }))} />
        </div>
        <FormField id={id("context.exit_time")} label="Exit all positions at" placeholder="15:15"
          hint="HH:MM IST, optional. Filling it sets the DSL to version 1.3."
          value={dsl.context.exit_time ?? ""} error={err("context.exit_time")}
          onValueChange={(v) => onChange(setExitTime(dsl, v))} />
        <fieldset className="studio-sessions" id={id("context.market_sessions")}>
          <legend>Forex market sessions</legend>
          <div className="studio-session-row">
            {MARKET_SESSIONS.map((s) => (
              <label className="rates-check" key={s.value}>
                <input type="checkbox" checked={sessions.includes(s.value)}
                  onChange={(e) => onChange(setMarketSessions(dsl, e.target.checked ? [...sessions, s.value] : sessions.filter((x) => x !== s.value)))} /> {s.label}
              </label>
            ))}
          </div>
          <p className="ui-field-hint">New entries are decided only while a chosen centre is in business hours. Choosing one sets the DSL to version 1.4. These rules only run on a Forex pair: an Indian instrument refuses them.</p>
          {err("context.market_sessions") && <p className="ui-field-error" role="alert">{err("context.market_sessions")}</p>}
        </fieldset>
        <p className="ui-field-hint">DSL version <Badge variant="status">{dsl.dsl_schema_version}</Badge></p>
      </section>

      <section className="studio-section" aria-label="Indicators">
        <h3>Indicators</h3>
        {dsl.indicators.length === 0 && <p className="ui-field-hint">No indicators.</p>}
        {dsl.indicators.map((ind, index) => (
          <div className="studio-pair" key={`${ind.id}-${index}`}>
            <p><strong>{ind.id}</strong> <span className="ui-field-hint">{ind.type}</span></p>
            {"period" in ind.params ? (
              <PeriodField id={id(pathOf("indicators", index, "params", "period"))} label={`${ind.id} period`}
                value={ind.params.period} error={err(pathOf("indicators", index, "params", "period"))}
                onCommit={(n) => onChange(setPeriod(dsl, index, n))} />
            ) : (
              <p className="ui-field-hint">{Object.entries(ind.params).map(([k, v]) => `${k} ${v}`).join(", ") || "no parameters"}</p>
            )}
          </div>
        ))}
      </section>

      {rules("entry")}
      {rules("exit")}
      {rules("short_entry")}
      {rules("short_exit")}

      <section className="studio-section" aria-label="Option selector">
        <h3>Option selector</h3>
        {dsl.option === undefined ? (
          <Button onClick={() => onChange(addOptionSelector(dsl))}>Trade options (add selector)</Button>
        ) : (
          <>
            <SelectField id={id("option.right")} label="Right" value={dsl.option.right} error={err("option.right")}
              options={[{ value: "CE" }, { value: "PE" }]} onValueChange={(v) => onChange(setIn(dsl, ["option", "right"], v))} />
            <FormField id={id("option.moneyness")} label="Moneyness" hint="ATM, ATM+1, ATM-2 ..." value={dsl.option.moneyness}
              error={err("option.moneyness")} onValueChange={(v) => onChange(setIn(dsl, ["option", "moneyness"], v))} />
            <SelectField id={id("option.expiry")} label="Expiry" value={dsl.option.expiry} error={err("option.expiry")}
              options={[{ value: "CURRENT_WEEK" }, { value: "NEXT_WEEK" }, { value: "CURRENT_MONTH" }]}
              onValueChange={(v) => onChange(setIn(dsl, ["option", "expiry"], v))} />
            <Button variant="ghost" onClick={() => onChange(removeOptionSelector(dsl))}>Remove option selector</Button>
          </>
        )}
      </section>

      <section className="studio-section" aria-label="Risk">
        <h3>Risk</h3>
        <div className="studio-pair">
          <SelectField id={id("risk.position_sizing.method")} label="Position sizing" value={dsl.risk.position_sizing.method}
            options={[{ value: "fixed_qty" }, { value: "percent_capital" }, { value: "risk_per_trade" }]}
            error={err("risk.position_sizing.method")} onValueChange={(v) => onChange(setIn(dsl, ["risk", "position_sizing", "method"], v))} />
          <FormField id={id("risk.position_sizing.value")} label="Sizing value" value={dsl.risk.position_sizing.value}
            error={err("risk.position_sizing.value")} onValueChange={(v) => onChange(setIn(dsl, ["risk", "position_sizing", "value"], v))} />
        </div>
        <div className="studio-pair">
          <SelectField id={id("risk.stop_loss.method")} label="Stop loss" value={dsl.risk.stop_loss.method}
            options={[{ value: "percent" }, { value: "atr" }, { value: "points" }]} error={err("risk.stop_loss.method")}
            onValueChange={(v) => onChange(setIn(dsl, ["risk", "stop_loss", "method"], v))} />
          <FormField id={id("risk.stop_loss.value")} label="Stop value" value={dsl.risk.stop_loss.value}
            error={err("risk.stop_loss.value")} onValueChange={(v) => onChange(setIn(dsl, ["risk", "stop_loss", "value"], v))} />
        </div>
        <label className="studio-switch">
          <input type="checkbox" checked={target != null}
            onChange={(e) => onChange(setIn(dsl, ["risk", "target"], e.target.checked ? { method: "rr", value: "2" } : undefined))} />
          Profit target
        </label>
        {target != null && (
          <div className="studio-pair">
            <SelectField id={id("risk.target.method")} label="Target" value={target.method}
              options={[{ value: "percent" }, { value: "atr" }, { value: "points" }, { value: "rr", label: "rr (risk multiple)" }]}
              error={err("risk.target.method")} onValueChange={(v) => onChange(setIn(dsl, ["risk", "target", "method"], v))} />
            <FormField id={id("risk.target.value")} label="Target value" value={target.value}
              error={err("risk.target.value")} onValueChange={(v) => onChange(setIn(dsl, ["risk", "target", "value"], v))} />
          </div>
        )}
        <label className="studio-switch">
          <input id={id("risk.trailing_stop.enabled")} type="checkbox" checked={trailing.enabled}
            onChange={(e) => onChange(setTrailing(dsl, { enabled: e.target.checked }))} />
          Trailing stop
        </label>
        {trailing.enabled && (
          <div className="studio-pair">
            <SelectField id={id("risk.trailing_stop.method")} label="Trailing method" value={trailing.method}
              options={[{ value: "percent" }, { value: "atr", label: "atr", disabled: !atrOk && trailing.method !== "atr" }]}
              hint={atrOk ? undefined : dsl.option ? "ATR trailing is not available for option strategies." : "ATR trailing needs an ATR indicator."}
              error={err("risk.trailing_stop.method")} onValueChange={(v) => onChange(setTrailing(dsl, { method: v as "percent" | "atr" }))} />
            <FormField id={id("risk.trailing_stop.value")} label={trailing.method === "atr" ? "ATR multiple" : "Trail percent"}
              value={trailing.value} error={err("risk.trailing_stop.value")}
              onValueChange={(v) => onChange(setTrailing(dsl, { value: v }))} />
          </div>
        )}
        <div className="studio-pair">
          <FormField id={id("risk.max_risk_per_trade")} label="Max risk per trade" hint="Optional amount" value={dsl.risk.max_risk_per_trade ?? ""}
            error={err("risk.max_risk_per_trade")} onValueChange={(v) => onChange(setIn(dsl, ["risk", "max_risk_per_trade"], v === "" ? undefined : v))} />
          <FormField id={id("risk.max_daily_loss")} label="Max daily loss" hint="Optional amount" value={dsl.risk.max_daily_loss ?? ""}
            error={err("risk.max_daily_loss")} onValueChange={(v) => onChange(setIn(dsl, ["risk", "max_daily_loss"], v === "" ? undefined : v))} />
        </div>
      </section>
    </div>
  );
}
