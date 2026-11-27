import { useId, useState, type InputHTMLAttributes } from "react";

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
  const description = [hint && `${fieldId}-hint`, error && `${fieldId}-error`].filter(Boolean).join(" ");
  return <div className="ui-field">
    <label htmlFor={fieldId}>{label}</label>
    {secret && saved && <span className="ui-field-saved">saved — leave blank to keep</span>}
    <input {...props} id={fieldId} type={secret ? "password" : type}
      autoComplete={secret ? "new-password" : props.autoComplete}
      {...(secret ? { value: secretValue } : value !== undefined ? { value } : { defaultValue })}
      aria-invalid={Boolean(error)} aria-describedby={description || undefined}
      onChange={(event) => {
        if (secret) setSecretValue(event.target.value);
        onValueChange?.(event.target.value);
      }} />
    {hint && <span id={`${fieldId}-hint`} className="ui-field-hint">{hint}</span>}
    {error && <span id={`${fieldId}-error`} className="ui-field-error" role="alert">{error}</span>}
  </div>;
}