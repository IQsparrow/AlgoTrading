import { useEffect, useState } from "react";
import type { StrategyDsl, ValidationIssue } from "../api/types";
import { TIMEFRAMES } from "../api/types";
import {
  addOptionSelector,
  atrTrailingAvailable,
  fieldId,
  issuesFor,
  pathOf,
  removeOptionSelector,
  removeRule,
  rulesView,
  operandText,
  MARKET_SESSIONS,
  marketSessionsOf,
  setExitTime,
  setIn,
  setMarketSessions,
  setTrailing,
  trailingOf,
  type Section,
} from "../lib/strategyForm";
import {
  LEG_PRESETS, MAX_LEGS, MAX_STEPS, NO_PAPER_NOTE, addLeg, addPartialStep, applyPreset, legsOf, partialMethods, partialOf, remainderText,
  removeLeg, removePartialStep, setLeg, setLegs, setMoveStopToEntry, setPartialEnabled, setPartialStep, usesVersion15,
} from "../lib/legs";
import {
  CONDITIONS, INDICATOR_KINDS, addIndicator, addRuleRow, canAddIndicator, hasShortRules as shortRulesOn, indicatorLabel, indicatorUses,
  kindOf, operandChoices, removeIndicator, setCondition, setIndicatorParam, setOperand, setShortRules, type OperandChoice,
} from "../lib/strategyBuilder";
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

const NUMBER = "__number__";

const SIZING = [
  { value: "fixed_qty", label: "Fixed quantity" },
  { value: "percent_capital", label: "% of capital" },
  { value: "risk_per_trade", label: "Amount at risk per trade" },
];
const SIZING_HINT: Record<string, string> = {
  fixed_qty: "Units per trade; for F&O a whole number of lots (e.g. 75 = one lot of 75).",
  percent_capital: "Percent of cash put into each trade.",
  risk_per_trade: "Rupees you accept to lose if the stop is hit; quantity follows from the stop.",
};
const LEVELS = [{ value: "percent", label: "Percent" }, { value: "points", label: "Points" }, { value: "atr", label: "ATR multiple" }];

/** A rule side: a price or an indicator from the list, or a number typed in. */
function OperandPicker({ id, label, value, choices, allowNumber, error, onChange }: {
  id?: string; label: string; value: string | { const: string }; choices: OperandChoice[]; allowNumber: boolean; error?: string;
  onChange: (next: string | { const: string }) => void;
}) {
  const isNumber = typeof value !== "string";
  const known = typeof value === "string" && choices.some((c) => c.value === value);
  const options = [
    ...choices.map((c) => ({ value: c.value, label: c.group === "Price" ? c.label : `${c.label}` })),
    ...(typeof value === "string" && !known ? [{ value, label: value === "" ? "Choose..." : `${value} (not defined)` }] : []),
    ...(allowNumber || isNumber ? [{ value: NUMBER, label: "A number..." }] : []),
  ];
  return (
    <div className="studio-operand">
      <SelectField id={isNumber ? undefined : id} label={label} value={isNumber ? NUMBER : value} options={options} error={isNumber ? undefined : error}
        onValueChange={(v) => onChange(v === NUMBER ? { const: isNumber ? value.const : "" } : v)} />
      {isNumber && (
        <FormField id={id} label={`${label} number`} value={value.const} inputMode="decimal" error={error}
          placeholder="e.g. 50" onValueChange={(v) => onChange({ const: v.trim() })} />
      )}
    </div>
  );
}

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
  // A block's own message, not those of the fields inside it, which show at their fields.
  const own = (path: string) => issues.filter((i) => i.path === path).map((i) => i.message.replace(/^Value error, /, "")).join(" ") || undefined;
  const trailing = trailingOf(dsl);
  const atrOk = atrTrailingAvailable(dsl);
  const target = dsl.risk.target;
  const sessions = marketSessionsOf(dsl);
  const legs = legsOf(dsl);
  const partial = partialOf(dsl);
  const hasShortRules = dsl.short_entry != null || dsl.short_exit != null;
  const levelMethods = legs ? [{ value: "percent", label: "percent of net premium" }, { value: "points", label: "points of net premium" }] : null;

  const choices = operandChoices(dsl);
  const rules = (section: Section) => {
    const view = rulesView(dsl, section);
    const group = dsl[section];
    if (view === null || !group) {
      return null;
    }
    return (
      <section className="studio-section" key={section} aria-label={SECTION_TITLES[section]}>
        <div className="studio-section-head">
          <h3>{SECTION_TITLES[section]}</h3>
          <SelectField
            id={id(pathOf(section, "op"))}
            label="Match"
            value={view.op}
            options={[{ value: "AND", label: "All of these" }, { value: "OR", label: "Any of these" }]}
            onValueChange={(v) => onChange(setIn(dsl, [section, "op"], v))}
            error={err(pathOf(section, "op"))}
          />
        </div>
        {view.rows.map((row) => {
          const base = pathOf(section, "conditions", row.index);
          const condition = group.conditions[row.index];
          if (condition.type === "group") return null;
          const opPath = `${base}.${condition.type === "compare" ? "op" : "direction"}`;
          return (
            <div className="studio-rule" key={row.index} role="group" aria-label={`${SECTION_TITLES[section]} rule ${row.index + 1}`}>
              <OperandPicker id={id(`${base}.left`)} label="When" value={condition.left} choices={choices} allowNumber={false}
                error={err(`${base}.left`)} onChange={(v) => onChange(setOperand(dsl, section, row.index, "left", v))} />
              <SelectField id={id(opPath)} label="Condition" value={row.type === "crossover" ? `cross_${row.op}` : row.op}
                options={CONDITIONS} error={err(opPath)}
                onValueChange={(v) => onChange(setCondition(dsl, section, row.index, v))} />
              <OperandPicker id={id(`${base}.right`)} label="Compared to" value={condition.right} choices={choices} allowNumber
                error={err(`${base}.right`) ?? (typeof condition.right !== "string" && operandText(condition.right) === "" ? "Type a number." : undefined)}
                onChange={(v) => onChange(setOperand(dsl, section, row.index, "right", v))} />
              <Button variant="ghost" aria-label={`Remove ${SECTION_TITLES[section]} rule ${row.index + 1}`}
                disabled={view.rows.length + view.groups <= 1} onClick={() => onChange(removeRule(dsl, section, row.index))}>
                Remove
              </Button>
            </div>
          );
        })}
        {own(pathOf(section, "conditions", 0)) && <p className="ui-field-error" role="alert">{own(pathOf(section, "conditions", 0))}</p>}
        {view.groups > 0 && <p className="ui-field-hint">{view.groups} nested group(s): edit them in the JSON tab.</p>}
        <div className="studio-leg-actions"><Button onClick={() => onChange(addRuleRow(dsl, section))}>Add rule</Button></div>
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
        <details className="studio-sessions-box" open={sessions.length > 0 || Boolean(err("context.market_sessions"))}>
        <summary>Forex market sessions <span className="ui-field-unit">· Forex pairs only{sessions.length > 0 ? ` · ${sessions.length} chosen` : ""}</span></summary>
        <fieldset className="studio-sessions" id={id("context.market_sessions")}>
          <legend className="sr-only">Forex market sessions</legend>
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
        </details>
        <p className="ui-field-hint studio-version">DSL version <Badge variant="status">{dsl.dsl_schema_version}</Badge>{usesVersion15(dsl) && <> <Badge variant="review">Backtest only</Badge></>}</p>
      </section>

      <section className="studio-section" aria-label="Indicators">
        <h3>Indicators</h3>
        {dsl.indicators.length === 0 && <p className="ui-field-hint">None yet. Add one only when a rule needs it; rules can also use the price alone.</p>}
        {dsl.indicators.map((ind, index) => {
          const kind = kindOf(ind.type);
          const uses = indicatorUses(dsl, index);
          return (
            <div className="studio-indicator" key={`${ind.id}-${index}`} role="group" aria-label={`Indicator ${indicatorLabel(ind)}`}>
              <div className="studio-indicator-name">
                <strong>{indicatorLabel(ind)}</strong>
                <span className="ui-field-hint">{kind?.help ?? ind.type}</span>
              </div>
              <div className="studio-indicator-params">
                {(kind?.params ?? []).map((p) => (
                  <PeriodField key={p.key} id={id(pathOf("indicators", index, "params", p.key))} label={p.label}
                    value={ind.params[p.key]} error={err(pathOf("indicators", index, "params", p.key)) ?? err(pathOf("indicators", index, "params"))}
                    onCommit={(n) => onChange(setIndicatorParam(dsl, index, p.key, n))} />
                ))}
              </div>
              <Button variant="ghost" aria-label={`Remove ${indicatorLabel(ind)}`} disabled={uses.length > 0}
                title={uses.length > 0 ? `Used by ${uses.join(", ")}` : undefined}
                onClick={() => onChange(removeIndicator(dsl, index))}>Remove</Button>
              {uses.length > 0 && <p className="ui-field-hint studio-indicator-uses">Used by {uses.join(", ")}.</p>}
            </div>
          );
        })}
        <div className="studio-add-indicator" role="group" aria-label="Add indicator">
          {INDICATOR_KINDS.map((k) => (
            <Button key={k.type} title={k.help} disabled={!canAddIndicator(dsl)} onClick={() => onChange(addIndicator(dsl, k.type))}>+ {k.label}</Button>
          ))}
        </div>
      </section>

      {rules("entry")}
      {rules("exit")}
      <label className="studio-switch">
        <input type="checkbox" checked={shortRulesOn(dsl)} disabled={legs !== null}
          onChange={(e) => onChange(setShortRules(dsl, e.target.checked))} />
        Also trade short <span className="ui-field-hint">futures, options and intraday equity; starts as the mirror of the long rules</span>
      </label>
      {rules("short_entry")}
      {rules("short_exit")}

      <details className="studio-section studio-more" open={legs !== null || dsl.option != null || Boolean(own("options"))}>
      <summary><h3>{legs ? "Option legs" : "Trade options"}</h3> <span className="ui-field-hint">optional · rules run on the index, the trade is in the option</span></summary>
      <section aria-label="Option selector">
        {legs ? (
          <>
            <p className="ui-field-hint">Backtest only. Each leg says BUY or SELL itself; all legs share one expiry and enter and exit together. Stop and target are measured on the net premium; no trailing stop, short rules or partial exits.</p>
            {own("options") && <p className="ui-field-error" role="alert">{own("options")}</p>}
            {legs.map((l, i) => {
              const base = `options[${i}]`;
              return (
                <div className="studio-leg" key={i} role="group" aria-label={`Leg ${i + 1}`}>
                  <SelectField id={id(`${base}.action`)} label="Action" value={l.action} options={[{ value: "BUY" }, { value: "SELL" }]}
                    error={err(`${base}.action`)} onValueChange={(v) => onChange(setLeg(dsl, i, { action: v as "BUY" | "SELL" }))} />
                  <SelectField id={id(`${base}.right`)} label="Right" value={l.right} options={[{ value: "CE" }, { value: "PE" }]}
                    error={err(`${base}.right`)} onValueChange={(v) => onChange(setLeg(dsl, i, { right: v as "CE" | "PE" }))} />
                  <FormField id={id(`${base}.moneyness`)} label="Moneyness" hint="ATM, ATM+1, ATM-2 ..." value={l.moneyness}
                    error={err(`${base}.moneyness`)} onValueChange={(v) => onChange(setLeg(dsl, i, { moneyness: v }))} />
                  <SelectField id={id(`${base}.expiry`)} label="Expiry" value={l.expiry} error={err(`${base}.expiry`)}
                    options={[{ value: "CURRENT_WEEK" }, { value: "NEXT_WEEK" }, { value: "CURRENT_MONTH" }]}
                    onValueChange={(v) => onChange(setLeg(dsl, i, { expiry: v as typeof l.expiry }))} />
                  <FormField id={id(`${base}.ratio`)} label="Ratio" hint="1 to 10" inputMode="numeric" value={String(l.ratio)} error={err(`${base}.ratio`)}
                    onValueChange={(v) => onChange(setLeg(dsl, i, { ratio: /^\d+$/.test(v) ? Number(v) : (v as unknown as number) }))} />
                  <Button variant="ghost" aria-label={`Remove leg ${i + 1}`} onClick={() => onChange(removeLeg(dsl, i))}>Remove</Button>
                </div>
              );
            })}
            <div className="studio-leg-actions">
              <Button onClick={() => onChange(addLeg(dsl))} disabled={legs.length >= MAX_LEGS}>Add leg</Button>
              <Button variant="ghost" onClick={() => onChange(setLegs(dsl, null))}>Remove option legs</Button>
            </div>
            {hasShortRules && <p className="ui-field-error" role="alert">Short rules are not allowed with option legs. Turn off "Also trade short" above.</p>}
          </>
        ) : dsl.option == null ? (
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
        {!legs && (
          <div className="studio-presets" role="group" aria-label="Option leg presets">
            <span className="ui-field-hint">Spreads (backtest only, DSL 1.5):</span>
            {LEG_PRESETS.map((p) => <Button key={p.id} onClick={() => onChange(applyPreset(dsl, p.id))}>{p.label}</Button>)}
          </div>
        )}
        {own("options") && !legs && <p className="ui-field-error" role="alert">{own("options")}</p>}
      </section>
      </details>

      <section className="studio-section" aria-label="Risk">
        <h3>Risk</h3>
        <div className="studio-pair">
          <SelectField id={id("risk.position_sizing.method")} label="Position sizing" value={dsl.risk.position_sizing.method}
            options={SIZING} hint={SIZING_HINT[dsl.risk.position_sizing.method]}
            error={err("risk.position_sizing.method")} onValueChange={(v) => onChange(setIn(dsl, ["risk", "position_sizing", "method"], v))} />
          <FormField id={id("risk.position_sizing.value")} label="Sizing value" value={dsl.risk.position_sizing.value}
            error={err("risk.position_sizing.value")} onValueChange={(v) => onChange(setIn(dsl, ["risk", "position_sizing", "value"], v))} />
        </div>
        <div className="studio-pair">
          <SelectField id={id("risk.stop_loss.method")} label="Stop loss" value={dsl.risk.stop_loss.method}
            options={levelMethods ?? LEVELS.map((l) => ({ ...l, disabled: l.value === "atr" && !dsl.indicators.some((i) => i.type === "ATR") && dsl.risk.stop_loss.method !== "atr" }))} error={err("risk.stop_loss.method")}
            hint={legs ? "Of the net premium (a percent stop may go up to 1000)." : undefined}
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
              options={levelMethods ?? [...LEVELS.map((l) => ({ ...l, disabled: l.value === "atr" && !dsl.indicators.some((i) => i.type === "ATR") && target.method !== "atr" })), { value: "rr", label: "Multiple of the stop (R)" }]}
              hint={legs ? "Of the net premium." : undefined} error={err("risk.target.method")} onValueChange={(v) => onChange(setIn(dsl, ["risk", "target", "method"], v))} />
            <FormField id={id("risk.target.value")} label="Target value" value={target.value}
              error={err("risk.target.value")} onValueChange={(v) => onChange(setIn(dsl, ["risk", "target", "value"], v))} />
          </div>
        )}
        <details className="studio-more" open={trailing.enabled || partial !== null || Boolean(dsl.risk.max_risk_per_trade) || Boolean(dsl.risk.max_daily_loss)}>
        <summary>More risk settings <span className="ui-field-hint">trailing stop, partial exits, loss caps</span></summary>
        <label className="studio-switch">
          <input id={id("risk.trailing_stop.enabled")} type="checkbox" checked={trailing.enabled} disabled={legs !== null}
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
        <label className="studio-switch">
          <input id={id("risk.partial_exits")} type="checkbox" checked={partial !== null} disabled={legs !== null}
            onChange={(e) => onChange(setPartialEnabled(dsl, e.target.checked))} />
          Partial exits
        </label>
        {legs && <p className="ui-field-hint">Not available with option legs.</p>}
        {partial !== null && (
          <div className="studio-partial" role="group" aria-label="Partial exits">
            <p className="ui-field-hint">{NO_PAPER_NOTE} Steps run nearest first; each closes a share of the original quantity.</p>
            {own("risk.partial_exits") && <p className="ui-field-error" role="alert">{own("risk.partial_exits")}</p>}
            {own("risk.partial_exits.steps") && <p className="ui-field-error" role="alert">{own("risk.partial_exits.steps")}</p>}
            {partial.steps.map((step, i) => {
              const base = `risk.partial_exits.steps[${i}]`;
              return (
                <div className="studio-step" key={i} role="group" aria-label={`Partial exit ${i + 1}`}>
                  <SelectField id={id(`${base}.method`)} label="Level" value={step.method} options={partialMethods(dsl)}
                    error={err(`${base}.method`)} onValueChange={(v) => onChange(setPartialStep(dsl, i, { method: v }))} />
                  <FormField id={id(`${base}.value`)} label="Level value" value={step.value} error={err(`${base}.value`)}
                    onValueChange={(v) => onChange(setPartialStep(dsl, i, { value: v }))} />
                  <FormField id={id(`${base}.close_percent`)} label="Close %" hint="Of the original quantity" value={step.close_percent}
                    error={err(`${base}.close_percent`)} onValueChange={(v) => onChange(setPartialStep(dsl, i, { close_percent: v }))} />
                  <Button variant="ghost" aria-label={`Remove partial exit ${i + 1}`} onClick={() => onChange(removePartialStep(dsl, i))}>Remove</Button>
                </div>
              );
            })}
            <p className="ui-field-hint" role="status">{remainderText(partial.steps)}</p>
            <div className="studio-leg-actions">
              <Button onClick={() => onChange(addPartialStep(dsl))} disabled={partial.steps.length >= MAX_STEPS}>Add step</Button>
            </div>
            <label className="studio-switch">
              <input type="checkbox" checked={partial.move_stop_to_entry} onChange={(e) => onChange(setMoveStopToEntry(dsl, e.target.checked))} />
              Move the stop to the entry after the first step
            </label>
          </div>
        )}
        <div className="studio-pair">
          <FormField id={id("risk.max_risk_per_trade")} label="Max risk per trade" hint="Optional amount" value={dsl.risk.max_risk_per_trade ?? ""}
            error={err("risk.max_risk_per_trade")} onValueChange={(v) => onChange(setIn(dsl, ["risk", "max_risk_per_trade"], v === "" ? undefined : v))} />
          <FormField id={id("risk.max_daily_loss")} label="Max daily loss" hint="Optional amount" value={dsl.risk.max_daily_loss ?? ""}
            error={err("risk.max_daily_loss")} onValueChange={(v) => onChange(setIn(dsl, ["risk", "max_daily_loss"], v === "" ? undefined : v))} />
        </div>
        </details>
      </section>
    </div>
  );
}
