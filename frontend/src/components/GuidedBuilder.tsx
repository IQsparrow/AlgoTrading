import { useMemo, useState } from "react";
import type { StrategyDsl, Timeframe } from "../api/types";
import { TIMEFRAMES } from "../api/types";
import {
  MARKETS, buildGuided, defaultsFor, guidedProblems, guidedSummary, ideasFor, offersBoth, usesAtTime, usesTimes,
  type Expiry, type GuidedChoices, type Idea, type Market,
} from "../lib/guidedBuilder";
import { LEG_PRESETS, type LegPresetId } from "../lib/legs";
import { RISE_CHOICES, SIDE_CHOICES, STRIKE_CHOICES } from "../lib/premiumBreakout";
import { MARKET_SESSIONS } from "../lib/strategyForm";
import { Badge } from "./ui/Badge";
import { Button } from "./ui/Button";
import { FormField } from "./ui/FormField";
import { SelectField } from "./ui/SelectField";

interface Props {
  /** The Forex side writes Forex strategies only, the Indian side everything else. */
  forex?: boolean;
  busy?: boolean;
  /** Creates the strategy and saves its first version. */
  onCreate: (name: string, dsl: StrategyDsl) => void;
  /** Puts the document in the form without saving it. */
  onOpenInForm: (dsl: StrategyDsl) => void;
}

const EXPIRIES = [
  { value: "CURRENT_WEEK", label: "This week's expiry" },
  { value: "NEXT_WEEK", label: "Next week's expiry" },
  { value: "CURRENT_MONTH", label: "This month's expiry" },
];
const BACKTEST_ONLY: Market[] = ["premium_breakout", "spread"];

/** A few plain steps (what, idea, times, risk) that write a complete strategy. */
export function GuidedBuilder({ forex = false, busy = false, onCreate, onOpenInForm }: Props) {
  const [c, setC] = useState<GuidedChoices>(() => defaultsFor(forex ? "forex" : "equity"));
  const set = (patch: Partial<GuidedChoices>) => setC((now) => ({ ...now, ...patch }));
  const problems = useMemo(() => guidedProblems(c), [c]);
  const ideas = ideasFor(c.market);
  const premium = c.market === "option" || c.market === "premium_breakout" || c.market === "spread";
  const fno = premium || c.market === "futures";
  const markets = MARKETS.filter((m) => Boolean(m.forex) === forex);
  // Forex has nothing to choose in the first step, so the steps number themselves.
  let steps = 0;
  const step = () => (steps += 1);

  return (
    <div className="studio-form guided" aria-label="Guided builder">
      {markets.length > 1 && <section className="studio-section" aria-label="What to trade">
        <h3>{step()}. What do you want to trade?</h3>
        <div className="guided-cards" role="group" aria-label="Market">
          {markets.map((m) => (
            <Button key={m.id} className="guided-card" aria-pressed={c.market === m.id} onClick={() => setC((now) => defaultsFor(m.id, now.name))}>
              <strong>{m.label}</strong>
              <span className="ui-field-hint">{m.help}</span>
            </Button>
          ))}
        </div>
      </section>}

      <section className="studio-section" aria-label="When to enter">
        <h3>{step()}. When should it enter?</h3>
        {ideas.length > 0 && (
          <div className="guided-cards" role="group" aria-label="Idea">
            {ideas.map((i) => (
              <Button key={i.id} className="guided-card" aria-pressed={c.idea === i.id} onClick={() => set({ idea: i.id as Idea })}>
                <strong>{i.label}</strong>
                <span className="ui-field-hint">{i.help}</span>
              </Button>
            ))}
          </div>
        )}
        {offersBoth(c) && (
          <SelectField label="Direction" value={c.direction} onValueChange={(v) => set({ direction: v as GuidedChoices["direction"] })}
            options={[{ value: "up", label: "Buy only" }, { value: "both", label: "Buy, and sell short on the opposite signal" }]} />
        )}
        {c.market === "option" && (
          <div className="studio-pair">
            <SelectField label="Option" value={c.right} onValueChange={(v) => set({ right: v as "CE" | "PE" })}
              options={[{ value: "CE", label: "Call (CE), on an up signal" }, { value: "PE", label: "Put (PE), on a down signal" }]} />
            <SelectField label="Expiry" value={c.expiry} options={EXPIRIES} onValueChange={(v) => set({ expiry: v as Expiry })} />
          </div>
        )}
        {c.market === "spread" && (
          <div className="studio-pair">
            <SelectField label="Spread" value={c.preset} onValueChange={(v) => set({ preset: v as LegPresetId })}
              options={LEG_PRESETS.map((p) => ({ value: p.id, label: p.label }))} />
            <SelectField label="Expiry" value={c.expiry} options={EXPIRIES} onValueChange={(v) => set({ expiry: v as Expiry })} />
          </div>
        )}
        {c.market === "premium_breakout" && (
          <>
            <div className="studio-pair">
              <SelectField label="Watch" value={c.breakout.sides} options={SIDE_CHOICES}
                onValueChange={(v) => set({ breakout: { ...c.breakout, sides: v as typeof c.breakout.sides } })} />
              <FormField label="Reference time" hint="HH:MM IST; the premium at this time is the starting point" value={c.breakout.reference_time}
                onValueChange={(v) => set({ breakout: { ...c.breakout, reference_time: v.trim() } })} />
            </div>
            <div className="studio-pair">
              <FormField label="Rise needed" inputMode="decimal" value={c.breakout.rise.value}
                onValueChange={(v) => set({ breakout: { ...c.breakout, rise: { ...c.breakout.rise, value: v.trim() } } })} />
              <SelectField label="Measured in" value={c.breakout.rise.method} options={RISE_CHOICES}
                onValueChange={(v) => set({ breakout: { ...c.breakout, rise: { ...c.breakout.rise, method: v as "points" | "percent" } } })} />
            </div>
            <div className="studio-pair">
              <SelectField label="Strike" value={String(c.breakout.strike_offset)} options={STRIKE_CHOICES}
                onValueChange={(v) => set({ breakout: { ...c.breakout, strike_offset: Number(v) } })} />
              <SelectField label="Expiry" value={c.breakout.expiry} options={EXPIRIES}
                onValueChange={(v) => set({ breakout: { ...c.breakout, expiry: v as Expiry } })} />
            </div>
          </>
        )}
      </section>

      <section className="studio-section" aria-label="Times">
        <h3>{step()}. At what times?</h3>
        <SelectField label="Bar size" value={c.timeframe} options={TIMEFRAMES.map((value) => ({ value, disabled: value === "1d" && c.market !== "futures" }))}
          onValueChange={(v) => set({ timeframe: v as Timeframe })} />
        {usesTimes(c) ? (
          <div className="studio-pair">
            {usesAtTime(c) ? (
              <FormField label="Enter at" hint="HH:MM IST" value={c.atTime} onValueChange={(v) => set({ atTime: v.trim() })} />
            ) : (
              <>
                <FormField label="Entries from" hint="HH:MM IST" value={c.entryFrom} onValueChange={(v) => set({ entryFrom: v.trim() })} />
                <FormField label="Entries until" hint="HH:MM IST" value={c.entryTo} onValueChange={(v) => set({ entryTo: v.trim() })} />
              </>
            )}
            <FormField label="Close everything at" hint="HH:MM IST; 15:15 keeps it intraday" value={c.exitAt} onValueChange={(v) => set({ exitAt: v.trim() })} />
          </div>
        ) : (
          <fieldset className="studio-sessions">
            <legend className="ui-field-hint">Enter only while these centres are open; none chosen means all day</legend>
            <div className="studio-session-row">
              {MARKET_SESSIONS.map((s) => (
                <label className="rates-check" key={s.value}>
                  <input type="checkbox" checked={c.sessions.includes(s.value)}
                    onChange={(e) => set({ sessions: e.target.checked ? [...c.sessions, s.value] : c.sessions.filter((x) => x !== s.value) })} /> {s.label}
                </label>
              ))}
            </div>
          </fieldset>
        )}
      </section>

      <section className="studio-section" aria-label="Risk">
        <h3>{step()}. How much, and when to stop?</h3>
        <div className="studio-pair">
          <SelectField label="Trade size" value={c.sizing} onValueChange={(v) => set({ sizing: v as GuidedChoices["sizing"], quantity: v === "percent_capital" ? "25" : c.market === "forex" ? "0.1" : "1" })}
            options={[{ value: "percent_capital", label: "Percent of capital" }, { value: "fixed_qty", label: c.market === "forex" ? "Fixed lots" : "Fixed quantity" }]} />
          <FormField label={c.sizing === "percent_capital" ? "Percent of capital" : c.market === "forex" ? "Lots per trade" : "Quantity per trade"} inputMode="decimal" value={c.quantity}
            hint={c.sizing === "percent_capital" ? (fno ? "Rounded down to whole lots" : "Of the cash at that moment") : c.market === "forex" ? "0.01 is a micro lot" : fno ? "Must be a whole number of lots; lot sizes are in Markets › Underlyings" : "Number of shares"}
            onValueChange={(v) => set({ quantity: v.trim() })} />
        </div>
        <div className="studio-pair">
          <FormField label="Stop loss %" inputMode="decimal" value={c.stop} hint={premium ? "Of the premium" : "Of the entry price"} onValueChange={(v) => set({ stop: v.trim() })} />
        </div>
        <div className="studio-pair">
          <SelectField label="Target" value={c.target} onValueChange={(v) => set({ target: v as GuidedChoices["target"] })}
            options={[{ value: "none", label: "No target" }, { value: "percent", label: premium ? "Percent of the premium" : "Percent" },
              ...(c.market === "spread" ? [] : [{ value: "rr", label: "Multiple of the stop" }])]} />
          {c.target !== "none" && <FormField label="Target value" inputMode="decimal" value={c.targetValue} onValueChange={(v) => set({ targetValue: v.trim() })} />}
        </div>
      </section>

      <section className="studio-section" aria-label="Your strategy">
        <h3>Your strategy {BACKTEST_ONLY.includes(c.market) && <Badge variant="review">Backtest only</Badge>}</h3>
        {problems.length > 0
          ? <ul className="ui-field-error" role="alert">{problems.map((p) => <li key={p}>{p}</li>)}</ul>
          : <p role="status">{guidedSummary(c)}</p>}
        <FormField label="Strategy name" value={c.name} onValueChange={(v) => set({ name: v })} disabled={busy} />
        <div className="studio-leg-actions">
          <Button variant="primary" busy={busy} disabled={problems.length > 0 || c.name.trim() === ""}
            title={c.name.trim() === "" ? "Give it a name first" : undefined} onClick={() => onCreate(c.name.trim(), buildGuided(c))}>Create and save</Button>
          <Button disabled={busy || problems.length > 0} onClick={() => onOpenInForm(buildGuided(c))}>Open in the form first</Button>
        </div>
      </section>
    </div>
  );
}
