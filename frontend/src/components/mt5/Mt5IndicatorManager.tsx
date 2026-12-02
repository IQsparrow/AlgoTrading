import { useState } from "react";
import type { Mt5IndicatorName } from "../../api/mt5";
import { checkParams, defOf, INDICATOR_DEFS, MAX_INDICATORS, newSpec, specLabel, type IndicatorSpec } from "../../lib/mt5Indicators";
import { Button } from "../ui/Button";
import { SelectField } from "../ui/SelectField";

interface Props {
  specs: IndicatorSpec[];
  onChange: (next: IndicatorSpec[]) => void;
  /** A request for an indicator failed; the server's own words. */
  errors?: Record<string, string>;
}

/**
 * Indicators on a broker chart: add as many as wanted, change their parameters, hide or remove each.
 * Overlays draw on the price pane; oscillators get a pane of their own.
 */
export function Mt5IndicatorManager({ specs, onChange, errors = {} }: Props) {
  const [adding, setAdding] = useState<Mt5IndicatorName>("EMA");
  const [editing, setEditing] = useState<string | null>(null);
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [problem, setProblem] = useState("");

  function add() {
    if (specs.length >= MAX_INDICATORS) {
      setProblem(`At most ${MAX_INDICATORS} indicators on a chart.`);
      return;
    }
    setProblem("");
    onChange([...specs, newSpec(adding, specs)]);
  }

  function edit(spec: IndicatorSpec) {
    setEditing(spec.id);
    setProblem("");
    setDraft(Object.fromEntries(Object.entries(spec.params).map(([k, v]) => [k, String(v)])));
  }

  function apply(spec: IndicatorSpec) {
    const params: Record<string, number> = {};
    for (const def of defOf(spec.name).params) {
      const text = (draft[def.key] ?? "").trim();
      params[def.key] = /^\d+$/.test(text) ? Number(text) : Number.NaN;
    }
    const refused = checkParams(spec.name, params);
    if (refused) {
      setProblem(refused);
      return;
    }
    setProblem("");
    setEditing(null);
    onChange(specs.map((s) => (s.id === spec.id ? { ...s, params } : s)));
  }

  return (
    <div className="mt5-indicators" role="group" aria-label="Indicators">
      <div className="mt5-indicator-add">
        <SelectField label="Indicator" value={adding} onValueChange={(v) => setAdding(v as Mt5IndicatorName)}
          options={INDICATOR_DEFS.map((d) => ({ value: d.name, label: `${d.label} (${d.kind === "overlay" ? "on price" : "own pane"})` }))} />
        <Button variant="primary" onClick={add}>Add indicator</Button>
      </div>
      {problem !== "" && <p className="ui-field-error" role="alert">{problem}</p>}
      {specs.length === 0 && <p className="ui-field-hint">No indicators yet.</p>}
      <ul className="mt5-indicator-list">
        {specs.map((spec) => (
          <li key={spec.id} className={spec.visible ? "" : "mt5-indicator-hidden"}>
            <span className="mt5-indicator-name">{specLabel(spec)}</span>
            <span className="ui-field-hint">{defOf(spec.name).kind === "overlay" ? "price" : "pane"}{spec.visible ? "" : " · hidden"}</span>
            <Button variant="ghost" aria-pressed={spec.visible} aria-label={`${spec.visible ? "Hide" : "Show"} ${specLabel(spec)}`}
              onClick={() => onChange(specs.map((s) => (s.id === spec.id ? { ...s, visible: !s.visible } : s)))}>{spec.visible ? "Hide" : "Show"}</Button>
            <Button variant="ghost" aria-label={`Edit ${specLabel(spec)}`} onClick={() => (editing === spec.id ? setEditing(null) : edit(spec))} disabled={defOf(spec.name).params.length === 0}>Edit</Button>
            <Button variant="ghost" aria-label={`Remove ${specLabel(spec)}`} onClick={() => { onChange(specs.filter((s) => s.id !== spec.id)); if (editing === spec.id) setEditing(null); }}>Remove</Button>
            {errors[spec.id] && <p className="ui-field-error" role="alert">{errors[spec.id]}</p>}
            {editing === spec.id && (
              <form className="mt5-indicator-edit" onSubmit={(e) => { e.preventDefault(); apply(spec); }}>
                {defOf(spec.name).params.map((def) => (
                  <label key={def.key}>{def.label}
                    <input inputMode="numeric" aria-label={`${specLabel(spec)} ${def.label}`} value={draft[def.key] ?? ""} onChange={(e) => setDraft({ ...draft, [def.key]: e.target.value })} />
                  </label>
                ))}
                <Button type="submit" variant="primary">Apply</Button>
                <Button onClick={() => setEditing(null)}>Cancel</Button>
              </form>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}
