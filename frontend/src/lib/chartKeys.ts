/** Keys a chart answers while it has focus (docs/30 section 3.2). Typing in a field never reaches them. */
export type ChartKeyAction = "forward" | "back" | "play" | "delete" | "escape" | "fullscreen";

/** True when the key press belongs to a text field, a select or an editable element. */
export function isTypingTarget(target: EventTarget | null): boolean {
  if (!target || typeof (target as HTMLElement).tagName !== "string") return false;
  const el = target as HTMLElement;
  const editable = el.isContentEditable || ["", "true", "plaintext-only"].includes(el.getAttribute?.("contenteditable") ?? "false");
  return editable || ["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName);
}

export function chartKeyAction(event: Pick<KeyboardEvent, "key" | "target" | "altKey" | "ctrlKey" | "metaKey">): ChartKeyAction | null {
  if (isTypingTarget(event.target) || event.altKey || event.ctrlKey || event.metaKey) return null;
  switch (event.key) {
    case "ArrowRight": return "forward";
    case "ArrowLeft": return "back";
    case " ": return "play";
    case "Delete":
    case "Backspace": return "delete";
    case "Escape": return "escape";
    case "f":
    case "F": return "fullscreen";
    default: return null;
  }
}
