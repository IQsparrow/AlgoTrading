import { useId, type TextareaHTMLAttributes } from "react";

interface Props extends Omit<TextareaHTMLAttributes<HTMLTextAreaElement>, "id" | "onChange" | "value"> {
  label: string;
  value: string;
  onValueChange: (value: string) => void;
  hint?: string;
  error?: string;
  id?: string;
}

/** Label above, hint and error below, like FormField, for multi-line text. */
export function TextAreaField({ label, value, onValueChange, hint, error, id, ...rest }: Props) {
  const generated = useId();
  const fieldId = id ?? generated;
  const described = [hint && `${fieldId}-hint`, error && `${fieldId}-error`].filter(Boolean).join(" ");
  return (
    <div className="ui-field">
      <label htmlFor={fieldId}>{label}</label>
      <textarea {...rest} id={fieldId} value={value} aria-invalid={Boolean(error)} aria-describedby={described || undefined}
        onChange={(event) => onValueChange(event.target.value)} />
      {hint && <span id={`${fieldId}-hint`} className="ui-field-hint">{hint}</span>}
      {error && <span id={`${fieldId}-error`} className="ui-field-error" role="alert">{error}</span>}
    </div>
  );
}
