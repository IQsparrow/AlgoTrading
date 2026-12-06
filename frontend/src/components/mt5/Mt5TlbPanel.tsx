import { useState } from "react";
import type { Mt5TlbOverlay } from "../../api/mt5";
import { checkTlb, DEFAULT_TLB, RESISTANCE_COLOR, SUPPORT_COLOR, type TlbSettings } from "../../lib/mt5Tlb";
import { istUtcTextIso } from "../../lib/mt5Market";
import { Button } from "../ui/Button";
import { SelectField } from "../ui/SelectField";

interface Props {
  settings: TlbSettings;
  onChange: (next: TlbSettings) => void;
  overlay: Mt5TlbOverlay | null;
  error: string;
}

const FIELDS: { key: "swing_length" | "retest_bars" | "stop_buffer_ticks" | "risk_reward" | "max_bars_in_trade"; label: string }[] = [
  { key: "swing_length", label: "Swing length" },
  { key: "retest_bars", label: "Retest bars" },
  { key: "stop_buffer_ticks", label: "Stop buffer (ticks)" },
  { key: "risk_reward", label: "Risk : reward" },
  { key: "max_bars_in_trade", label: "Max bars in trade (0 = off)" },
];

/**
 * Trendline Breaker on the chart. The lines and markers come from the server's model run on stored closed
 * bars (bid prices); nothing is worked out in the browser, and in a replay no later bar is used.
 */
export function Mt5TlbPanel({ settings, onChange, overlay, error }: Props) {
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [problem, setProblem] = useState("");
  const text = (key: (typeof FIELDS)[number]["key"]): string => draft[key] ?? String(settings[key]);

  function apply() {
    const next: TlbSettings = {
      ...settings,
      swing_length: Number(text("swing_length")),
      retest_bars: Number(text("retest_bars")),
      stop_buffer_ticks: Number(text("stop_buffer_ticks")),
      risk_reward: text("risk_reward").trim(),
      max_bars_in_trade: Number(text("max_bars_in_trade")),
      direction: (draft.direction as TlbSettings["direction"] | undefined) ?? settings.direction,
    };
    const refused = checkTlb(next);
    setProblem(refused ?? "");
    if (refused === null) {
      setDraft({});
      onChange(next);
    }
  }

  const recent = overlay === null ? [] : overlay.events.filter((e) => e.kind !== "dropped").slice(-6).reverse();

  return (
    <section className="ui-card mt5-tlb" aria-label="Trendline Breaker">
      <h3>Trendline Breaker</h3>
      <label className="mt5-tlb-switch">
        <input type="checkbox" checked={settings.on} onChange={(e) => onChange({ ...settings, on: e.target.checked })} />
        Show on chart
      </label>
      {settings.on && (
        <>
          <form className="mt5-tlb-form" onSubmit={(e) => { e.preventDefault(); apply(); }}>
            <SelectField label="Direction" value={draft.direction ?? settings.direction} onValueChange={(v) => setDraft({ ...draft, direction: v })}
              options={[{ value: "both", label: "Both" }, { value: "long", label: "Long only" }, { value: "short", label: "Short only" }]} />
            {FIELDS.map((f) => (
              <label key={f.key}>{f.label}
                <input inputMode="decimal" aria-label={f.label} value={text(f.key)} onChange={(e) => setDraft({ ...draft, [f.key]: e.target.value })} />
              </label>
            ))}
            <div className="mt5-tlb-buttons">
              <Button type="submit" variant="primary">Apply</Button>
              <Button onClick={() => { setDraft({}); setProblem(""); onChange({ ...DEFAULT_TLB, on: true }); }}>Defaults</Button>
            </div>
          </form>
          {problem !== "" && <p className="ui-field-error" role="alert">{problem}</p>}
          {error !== "" && <p className="ui-field-error" role="alert">{error}</p>}
          <p className="ui-field-hint">
            <span style={{ color: `var(${RESISTANCE_COLOR})` }}>Resistance</span> (long breaks) and <span style={{ color: `var(${SUPPORT_COLOR})` }}>support</span> (short
            breaks), dashed once broken. Markers: B, S, TP, SL, X, CLOSE. Drawn from closed bars on bid prices; a replay never shows a later bar.
          </p>
          {overlay !== null && (
            <>
              <p className="ui-field-hint" title={overlay.hash}>{overlay.bars.toLocaleString("en-US")} bars read · result {overlay.hash.slice(0, 12)}</p>
              {recent.length === 0 ? <p className="ui-field-hint">No event in these bars yet.</p> : (
                <ul className="mt5-tlb-events" aria-label="Latest events">
                  {recent.map((e) => (
                    <li key={`${e.epoch}-${e.kind}-${e.side}`} title={istUtcTextIso(e.time).utc}>
                      {istUtcTextIso(e.time).ist} · {e.side} {e.kind.replace("_", " ")}{e.price !== null ? ` at ${e.price}` : ""}
                    </li>
                  ))}
                </ul>
              )}
            </>
          )}
        </>
      )}
    </section>
  );
}
