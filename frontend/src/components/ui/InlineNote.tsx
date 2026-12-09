import { CircleAlert, Info } from "lucide-react";
import type { ReactNode } from "react";
import { Button } from "./Button";

type Tone = "info" | "warn" | "danger";

/**
 * A one-line note about the state of a screen or panel that does not stop trading (docs/30 section 3.3).
 * It is as wide as its text, never a full-width strip: the shell keeps the one full-width banner.
 */
export function InlineNote({ tone = "info", text, action, help }: { tone?: Tone; text: string; action?: { label: string; onClick: () => void }; help?: ReactNode }) {
  return (
    <p className={`ui-note ui-note-${tone}`} role={tone === "info" ? "status" : "alert"}>
      <span className="ui-note-icon" aria-hidden="true">{tone === "info" ? <Info size={14} /> : <CircleAlert size={14} />}</span>
      <span className="ui-note-text">{text}</span>
      {help}
      {action && <Button variant="ghost" onClick={action.onClick}>{action.label}</Button>}
    </p>
  );
}
