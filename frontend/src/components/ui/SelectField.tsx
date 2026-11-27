import { useId, type SelectHTMLAttributes } from "react";

interface Props extends Omit<SelectHTMLAttributes<HTMLSelectElement>, "id" | "onChange"> {
  label: string;
  options: { value: string; label?: string; disabled?: boolean }[];
  value: string;
  onValueChange: (value: string) => void;
  hint?: string;
  error?: string;
  id?: string;
}

/** Label above, hint and error below, like FormField, for a closed list of choices. */
export function SelectField({ label, options, value, onValueChange, hint, error, id, ...rest }: Props) {
  const generated = useId();
  const fieldId = id ?? generated;
  const described = [hint && `${fieldId}-hint`, error && `${fieldId}-error`].filter(Boolean).join(" ");
  return (
    <div className="ui-field">
      <label htmlFor={fieldId}>{label}</label>
      <select
        {...rest}
        id={fieldId}
        value={value}
        aria-invalid={Boolean(error)}
        aria-describedby={described || undefined}
        onChange={(event) => onValueChange(event.target.value)}
      >
        {options.map((o) => (
          <option key={o.value} value={o.value} disabled={o.disabled}>
            {o.label ?? o.value}
          </option>
        ))}
      </select>
      {hint && (
        <span id={`${fieldId}-hint`} className="ui-field-hint">
          {hint}
        </span>
      )}
      {error && (
        <span id={`${fieldId}-error`} className="ui-field-error" role="alert">
          {error}
        </span>
      )}
    </div>
  );
}
