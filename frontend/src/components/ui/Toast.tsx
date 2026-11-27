import { useEffect, useRef } from "react";
import { X } from "lucide-react";
import { Button } from "./Button";

interface Props { message: string; tone?: "success" | "info" | "error"; onDismiss: () => void }

export function Toast({ message, tone = "success", onDismiss }: Props) {
  const dismiss = useRef(onDismiss);
  useEffect(() => { dismiss.current = onDismiss; }, [onDismiss]);
  useEffect(() => {
    if (tone === "error") return;
    const timer = window.setTimeout(() => dismiss.current(), 4000);
    return () => window.clearTimeout(timer);
  }, [message, tone]);
  return <div className={`ui-toast ui-toast-${tone}`} role={tone === "error" ? "alert" : "status"}>
    <span>{message}</span><Button variant="ghost" onClick={onDismiss} aria-label="Dismiss notification"
      title="Dismiss notification"><X size={18} aria-hidden="true" /></Button>
  </div>;
}