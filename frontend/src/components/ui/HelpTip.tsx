import { useId, useRef, useState, type CSSProperties, type ReactNode } from "react";

const EDGE = 16;

/**
 * Help text behind a small "?" button (docs/30 section 3.3): shown on hover, keyboard focus or a click, and
 * closed with Escape. The text stays in the page and is linked to the button, so screen readers still read it.
 */
export function HelpTip({ label, children }: { label: string; children: ReactNode }) {
  const id = useId();
  const [open, setOpen] = useState(false);
  const [shift, setShift] = useState(0);
  const text = useRef<HTMLSpanElement>(null);
  // Centred under the "?", the text could run off a narrow screen: move it back inside, 16 px from the edge.
  const place = () => {
    const el = text.current;
    if (!el) return;
    const box = el.getBoundingClientRect();
    const left = box.left - shift;
    const right = box.right - shift;
    const width = document.documentElement.clientWidth;
    setShift(left < EDGE ? EDGE - left : right > width - EDGE ? width - EDGE - right : 0);
  };
  return (
    <span className={`ui-help${open ? " open" : ""}`} onMouseEnter={place} onFocus={place}
      style={{ "--help-shift": `${shift}px` } as CSSProperties}>
      <button type="button" className="ui-help-button" aria-label={`Help: ${label}`} aria-describedby={id} aria-expanded={open}
        onClick={() => { place(); setOpen((o) => !o); }} onBlur={() => setOpen(false)}
        onKeyDown={(event) => {
          if (event.key === "Escape" && open) {
            event.stopPropagation();
            setOpen(false);
          }
        }}>?</button>
      <span id={id} ref={text} role="tooltip" className="ui-help-text">{children}</span>
    </span>
  );
}
