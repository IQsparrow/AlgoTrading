import type { PillTone } from "../../lib/shell";

/** Dot and text for feed and deployment state; the text carries the meaning, not the colour. */
export function StatusPill({ tone, children }: { tone: PillTone; children: string }) {
  return (
    <span className={`status-pill status-${tone}`}>
      <span className="status-dot" aria-hidden="true" />
      {children}
    </span>
  );
}
