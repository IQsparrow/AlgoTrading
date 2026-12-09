import { useId, useState, type ReactNode } from "react";

/**
 * Help text behind a small "?" button (docs/30 section 3.3): shown on hover, keyboard focus or a click, and
 * closed with Escape. The text stays in the page and is linked to the button, so screen readers still read it.
 */
export function HelpTip({ label, children }: { label: string; children: ReactNode }) {
  const id = useId();
  const [open, setOpen] = useState(false);
  return (
    <span className={`ui-help${open ? " open" : ""}`}>
      <button type="button" className="ui-help-button" aria-label={`Help: ${label}`} aria-describedby={id} aria-expanded={open}
        onClick={() => setOpen((o) => !o)} onBlur={() => setOpen(false)}
        onKeyDown={(event) => {
          if (event.key === "Escape" && open) {
            event.stopPropagation();
            setOpen(false);
          }
        }}>?</button>
      <span id={id} role="tooltip" className="ui-help-text">{children}</span>
    </span>
  );
}
