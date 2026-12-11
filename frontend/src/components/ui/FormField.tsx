import { useId, useState, type InputHTMLAttributes } from "react";
import { isUnitHint } from "../../lib/fieldHint";

type InputProps = Omit<InputHTMLAttributes<HTMLInputElement>, "id" | "type" | "value" | "defaultValue" | "onChange">;
type Props = InputProps & {
  label: string; hint?: string; error?: string; id?: string; onValueChange?: (value: string) => void;
} & ({ secret: true; saved?: boolean; value?: never; defaultValue?: never; type?: never }
  | { secret?: false; saved?: never; value?: string; defaultValue?: string; type?: string });

export function FormField({ label, hint, error, id, secret, saved, value, defaultValue,
  type = "text", onValueChange, ...props }: Props) {
  const generated = useId();
  const fieldId = id ?? generated;
  const [secretValue, setSecretValue] = useState("");
  // A short hint ("IST", "HH:MM IST", "Optional") reads as a unit beside the label, not as a line of its own.
  const unit = hint !== undefined && isUnitHint(hint) ? hint : undefined;
  const below = unit === undefined ? hint : undefined;
  const description = [hint && `${fieldId}-hint`, error && `${fieldId}-error`].filter(Boolean).join(" ");
  return <div className="ui-field">
    {unit === undefined ? <label htmlFor={fieldId}>{label}</label> : (
      <span className="ui-field-label-row">
        <label htmlFor={fieldId}>{label}</label>
        <span id={`${fieldId}-hint`} className="ui-field-unit">{unit}</span>
      </span>
    )}
    {secret && saved && <span className="ui-field-saved">saved — leave blank to keep</span>}
    <input {...props} id={fieldId} type={secret ? "password" : type}
      autoComplete={secret ? "new-password" : props.autoComplete}
      {...(secret ? { value: secretValue } : value !== undefined ? { value } : { defaultValue })}
      aria-invalid={Boolean(error)} aria-describedby={description || undefined}
      onChange={(event) => {
        if (secret) setSecretValue(event.target.value);
        onValueChange?.(event.target.value);
      }} />
    {below && <span id={`${fieldId}-hint`} className="ui-field-hint">{below}</span>}
    {error && <span id={`${fieldId}-error`} className="ui-field-error" role="alert">{error}</span>}
  </div>;
}
