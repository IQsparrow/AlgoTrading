import type { PremiumBreakout, StrategyDsl, ValidationIssue } from "../api/types";
import { BREAKOUT_HELP, RISE_CHOICES, SIDE_CHOICES, STRIKE_CHOICES, patchBreakout, setBreakout } from "../lib/premiumBreakout";
import { fieldId, issuesFor } from "../lib/strategyForm";
import { Button } from "./ui/Button";
import { FormField } from "./ui/FormField";
import { SelectField } from "./ui/SelectField";

interface Props {
  dsl: StrategyDsl;
  block: PremiumBreakout;
  issues: ValidationIssue[];
  onChange: (next: StrategyDsl) => void;
}

const EXPIRIES = [
  { value: "CURRENT_WEEK", label: "This week's expiry" },
  { value: "NEXT_WEEK", label: "Next week's expiry" },
  { value: "CURRENT_MONTH", label: "This month's expiry" },
];

/** The fields of a premium breakout (rule document 1.8): what to watch, from when, and how far it must rise. */
export function PremiumBreakoutFields({ dsl, block, issues, onChange }: Props) {
  const err = (path: string) => issuesFor(issues, `premium_breakout.${path}`).join(" ") || undefined;
  const id = (path: string) => fieldId(`premium_breakout.${path}`);
  const own = issues.filter((i) => i.path === "premium_breakout").map((i) => i.message.replace(/^Value error, /, "")).join(" ");
  const patch = (next: Partial<PremiumBreakout>) => onChange(patchBreakout(dsl, next));
  return (
    <div className="studio-breakout" role="group" aria-label="Premium breakout">
      <p className="ui-field-hint">{BREAKOUT_HELP}</p>
      {own && <p className="ui-field-error" role="alert">{own}</p>}
      <div className="studio-pair">
        <SelectField id={id("sides")} label="Watch" value={block.sides} options={SIDE_CHOICES} error={err("sides")}
          onValueChange={(v) => patch({ sides: v as PremiumBreakout["sides"] })} />
        <FormField id={id("reference_time")} label="Reference time" hint="HH:MM IST, for example 09:45" value={block.reference_time}
          error={err("reference_time")} onValueChange={(v) => patch({ reference_time: v.trim() })} />
      </div>
      <div className="studio-pair">
        <FormField id={id("rise.value")} label="Rise needed" inputMode="decimal" value={block.rise.value} error={err("rise.value")}
          onValueChange={(v) => patch({ rise: { ...block.rise, value: v.trim() } })} />
        <SelectField id={id("rise.method")} label="Measured in" value={block.rise.method} options={RISE_CHOICES} error={err("rise.method")}
          onValueChange={(v) => patch({ rise: { ...block.rise, method: v as PremiumBreakout["rise"]["method"] } })} />
      </div>
      <div className="studio-pair">
        <SelectField id={id("strike_offset")} label="Strike" value={String(block.strike_offset)} options={STRIKE_CHOICES} error={err("strike_offset")}
          hint="Fixed from the index at the reference time; the same distance for the call and the put."
          onValueChange={(v) => patch({ strike_offset: Number(v) })} />
        <SelectField id={id("expiry")} label="Expiry" value={block.expiry} options={EXPIRIES} error={err("expiry")}
          onValueChange={(v) => patch({ expiry: v as PremiumBreakout["expiry"] })} />
      </div>
      <Button variant="ghost" onClick={() => onChange(setBreakout(dsl, false))}>Remove premium breakout</Button>
    </div>
  );
}
