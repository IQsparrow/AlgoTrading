import { useState } from "react";
import type { ImporterInfo } from "../api/strategyImport";
import type { Instrument } from "../api/types";
import { AI_CONSENT_OPTION, AI_CONSENT_WARNING, INSTRUMENT_OPTION, TRADE_HISTORY_HINT } from "../lib/botAnalysis";
import { InstrumentPicker } from "./InstrumentPicker";
import { FormField } from "./ui/FormField";
import { SelectField } from "./ui/SelectField";

interface Props {
  importer: ImporterInfo;
  values: Record<string, string>;
  onChange: (name: string, value: string) => void;
  disabled?: boolean;
}

/** The extra inputs an analyser declares in `options`, built from the list; two names get their own control. */
export function ImportOptions({ importer, values, onChange, disabled = false }: Props) {
  const [instrument, setInstrument] = useState<Instrument | null>(null);
  const options = importer.options ?? [];
  if (options.length === 0) return null;
  return (
    <div className="import-options">
      {importer.id === "trade_history" && <p className="ui-field-hint">{TRADE_HISTORY_HINT}</p>}
      {options.map((option) => {
        if (option.name === INSTRUMENT_OPTION) {
          return (
            <div key={option.name} className="ui-field">
              <InstrumentPicker label={option.label} selected={instrument} placeholder="Choose an instrument" disabled={disabled}
                onSelect={(i) => { setInstrument(i); onChange(option.name, i.id); }} />
              {option.help && <span className="ui-field-hint">{option.help}</span>}
            </div>
          );
        }
        if (option.name === AI_CONSENT_OPTION) {
          return (
            <div key={option.name} className="ui-field">
              <label className="import-consent">
                <input type="checkbox" checked={values[option.name] === "yes"} disabled={disabled}
                  onChange={(e) => onChange(option.name, e.target.checked ? "yes" : "")} /> {option.label}
              </label>
              <span className="ui-field-hint">{AI_CONSENT_WARNING}</span>
            </div>
          );
        }
        if (option.choices.length > 0) {
          return (
            <SelectField key={option.name} label={option.label} value={values[option.name] ?? ""} disabled={disabled}
              hint={option.help || undefined} onValueChange={(v) => onChange(option.name, v)}
              options={[{ value: "", label: "Choose...", disabled: option.required }, ...option.choices.map((c) => ({ value: c }))]} />
          );
        }
        return (
          <FormField key={option.name} label={option.label} value={values[option.name] ?? ""} disabled={disabled}
            hint={option.help || undefined} onValueChange={(v) => onChange(option.name, v)} />
        );
      })}
    </div>
  );
}
