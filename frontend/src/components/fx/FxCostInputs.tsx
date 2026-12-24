import type { CostForm, Problems } from "../../lib/fx";
import { FormField } from "../ui/FormField";

interface Props {
  value: CostForm;
  onChange: (next: CostForm) => void;
  problems: Problems;
  /** A broker symbol: its spread and swap come from the symbol, so those fields are not offered. */
  broker?: boolean;
}

/** Cost model overrides. An empty field keeps the simulation default. */
export function FxCostInputs({ value, onChange, problems, broker = false }: Props) {
  const set = (key: keyof CostForm) => (text: string) => onChange({ ...value, [key]: key === "commissionCurrency" ? text.toUpperCase() : text });
  return (
    <fieldset className="rates-group fx-costs">
      <legend>{broker ? "Costs (spread and swap come from the symbol)" : "Costs (empty keeps the default)"}</legend>
      {!broker && <FormField label="Spread (pips)" value={value.spreadPips} onValueChange={set("spreadPips")} inputMode="decimal" hint="Empty: the bar's own spread, or the pair's typical spread" error={problems.spreadPips} />}
      <FormField label="Slippage (pips)" value={value.slippagePips} onValueChange={set("slippagePips")} inputMode="decimal" hint="Added against you on every fill" error={problems.slippagePips} />
      <FormField label="Commission per lot" value={value.commission} onValueChange={set("commission")} inputMode="decimal" hint="Per side, per standard lot" error={problems.commission} />
      <FormField label="Commission currency" value={value.commissionCurrency} onValueChange={set("commissionCurrency")} maxLength={3} error={problems.commissionCurrency} />
      {!broker && <FormField label="Swap long (pips per night)" value={value.swapLong} onValueChange={set("swapLong")} inputMode="decimal" hint="Negative is a charge" error={problems.swapLong} />}
      {!broker && <FormField label="Swap short (pips per night)" value={value.swapShort} onValueChange={set("swapShort")} inputMode="decimal" hint="Negative is a charge" error={problems.swapShort} />}
      <FormField label="Spread limit (pips)" value={value.maxSpreadPips} onValueChange={set("maxSpreadPips")} inputMode="decimal" hint="An entry is refused above this" error={problems.maxSpreadPips} />
    </fieldset>
  );
}
