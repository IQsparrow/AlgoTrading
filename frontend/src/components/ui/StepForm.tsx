import { Check } from "lucide-react";
import { useId, useState, type ReactNode } from "react";
import { Button } from "./Button";

export interface FormStep {
  id: string;
  label: string;
  content: ReactNode;
  /** Shown with a tick in the step list when everything this step needs is filled in. */
  complete?: boolean;
}

interface Props {
  /** The form's name, for screen readers ("New bot"). */
  label: string;
  steps: FormStep[];
  /** The last step: a summary of the choices and the button that creates the item. */
  review: { label?: string; content: ReactNode };
  /** Shown in the footer on every step. */
  onCancel?: () => void;
  cancelDisabled?: boolean;
}

/**
 * A long create form split into steps with a summary at the end (docs/30 section 3.7).
 * Steps can be visited in any order. Every step stays in the page while hidden, so nothing typed is lost
 * and the summary can name what is still missing.
 */
export function StepForm({ label, steps, review, onCancel, cancelDisabled }: Props) {
  const all = [...steps, { id: "review", label: review.label ?? "Review", content: review.content, complete: undefined }];
  const [index, setIndex] = useState(0);
  const base = useId();
  const last = all.length - 1;

  return (
    <div className="ui-steps" role="group" aria-label={label}>
      <ol className="ui-steps-list" aria-label={`${label} steps`}>
        {all.map((step, i) => (
          <li key={step.id}>
            <button type="button" className="ui-steps-tab" aria-current={i === index ? "step" : undefined}
              aria-label={step.complete ? `${step.label}, done` : undefined}
              aria-controls={`${base}-${step.id}`} onClick={() => setIndex(i)}>
              <span className="ui-steps-num" aria-hidden="true">{step.complete ? <Check size={12} /> : i + 1}</span>
              {step.label}
            </button>
          </li>
        ))}
      </ol>
      {all.map((step, i) => (
        <section key={step.id} id={`${base}-${step.id}`} className="ui-steps-panel" aria-label={step.label} hidden={i !== index}>
          {step.content}
        </section>
      ))}
      <div className="ui-steps-footer">
        {index > 0 && <Button onClick={() => setIndex(index - 1)}>Back</Button>}
        {index < last && <Button variant={index === last - 1 ? "primary" : "secondary"} onClick={() => setIndex(index + 1)}>
          {index === last - 1 ? `Next: ${all[last].label}` : "Next"}
        </Button>}
        {onCancel && <Button variant="ghost" onClick={onCancel} disabled={cancelDisabled}>Cancel</Button>}
      </div>
    </div>
  );
}

/** A two-column list of the choices made, for the review step. */
export function StepSummary({ items }: { items: { label: string; value: ReactNode; missing?: boolean }[] }) {
  return (
    <dl className="ui-steps-summary">
      {items.map((item) => (
        <div key={item.label} className={item.missing ? "missing" : undefined}>
          <dt>{item.label}</dt>
          <dd>{item.missing ? "Not chosen yet" : item.value}</dd>
        </div>
      ))}
    </dl>
  );
}
