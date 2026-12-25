import { useId, type SelectHTMLAttributes } from "react";

interface Option { value: string; label?: string; disabled?: boolean; group?: string }

interface Props extends Omit<SelectHTMLAttributes<HTMLSelectElement>, "id" | "onChange"> {
  label: string;
  /** Neighbours with the same `group` are shown under that heading. */
  options: Option[];
  value: string;
  onValueChange: (value: string) => void;
  hint?: string;
  error?: string;
  id?: string;
}

const item = (o: Option) => (
  <option key={o.value} value={o.value} disabled={o.disabled}>
    {o.label ?? o.value}
  </option>
);

function grouped(options: Option[]): [string | undefined, Option[]][] {
  const runs: [string | undefined, Option[]][] = [];
  for (const option of options) {
    const last = runs[runs.length - 1];
    if (last !== undefined && last[0] === option.group) last[1].push(option);
    else runs.push([option.group, [option]]);
  }
  return runs;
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
        {grouped(options).map(([group, list]) => (group === undefined ? list.map(item) : <optgroup key={group} label={group}>{list.map(item)}</optgroup>))}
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
