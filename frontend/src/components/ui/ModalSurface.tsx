import { useEffect, useId, useRef, type ReactNode } from "react";
import { createPortal } from "react-dom";

const activeModals: HTMLElement[] = [];
const focusable = 'button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), a[href], [tabindex="0"]';

interface Props { open: boolean; title: string; onClose: () => void; children: ReactNode; drawer?: boolean }

export function ModalSurface({ open, title, onClose, children, drawer }: Props) {
  const titleId = useId();
  const surface = useRef<HTMLDivElement>(null);
  const close = useRef(onClose);
  useEffect(() => { close.current = onClose; }, [onClose]);
  useEffect(() => {
    if (!open || !surface.current) return;
    const element = surface.current;
    const previous = document.activeElement as HTMLElement | null;
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    activeModals.push(element);
    const controls = () => Array.from(element.querySelectorAll<HTMLElement>(focusable))
      .filter((control) => !control.hidden && control.getAttribute("aria-hidden") !== "true");
    (controls()[0] ?? element).focus();
    const isTop = () => activeModals[activeModals.length - 1] === element;
    const onKey = (event: KeyboardEvent) => {
      if (!isTop()) return;
      if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); close.current(); }
      if (event.key === "Tab") {
        const targets = controls();
        const first = targets[0] ?? element;
        const last = targets[targets.length - 1] ?? element;
        if (!targets.length || (event.shiftKey && document.activeElement === first)
          || (!event.shiftKey && document.activeElement === last)) {
          event.preventDefault(); (event.shiftKey ? last : first).focus();
        }
      }
    };
    const onFocus = (event: FocusEvent) => {
      if (isTop() && !element.contains(event.target as Node)) (controls()[0] ?? element).focus();
    };
    document.addEventListener("keydown", onKey, true);
    document.addEventListener("focusin", onFocus);
    return () => {
      activeModals.splice(activeModals.indexOf(element), 1);
      document.removeEventListener("keydown", onKey, true);
      document.removeEventListener("focusin", onFocus);
      document.body.style.overflow = overflow;
      if (previous?.isConnected) previous.focus();
    };
  }, [open]);
  if (!open) return null;
  return createPortal(<div className={`ui-overlay ${drawer ? "ui-overlay-drawer" : ""}`}
    onMouseDown={(event) => { if (event.target === event.currentTarget) onClose(); }}>
    <div ref={surface} className={drawer ? "ui-drawer" : "ui-dialog"} role="dialog"
      aria-modal="true" aria-labelledby={titleId} tabIndex={-1}>
      <h2 id={titleId}>{title}</h2>{children}
    </div>
  </div>, document.body);
}