import type { PillTone } from "../../lib/shell";

/** Dot and text for feed and deployment state; the text carries the meaning, not the colour. */
type State = "running" | "paused" | "halted" | "stopped";
const STATE_TONES: Record<State, PillTone> = { running: "green", paused: "amber", halted: "red", stopped: "grey" };

export function StatusPill({ tone = "grey", state, children }: { tone?: PillTone; state?: State; children?: string }) {
  return (
    <span className={`status-pill status-${state ? STATE_TONES[state] : tone}`}>
      <span className="status-dot" aria-hidden="true" />
      {children ?? (state ? state.charAt(0).toUpperCase() + state.slice(1) : "Unknown")}
    </span>
  );
}
