import { LoaderCircle } from "lucide-react";
import type { ButtonHTMLAttributes } from "react";

export type ButtonVariant = "primary" | "secondary" | "ghost" | "danger" | "ai";

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  busy?: boolean;
  busyLabel?: string;
}

export function Button({ variant = "secondary", busy = false, busyLabel, disabled,
  children, className = "", type = "button", ...props }: ButtonProps) {
  return <button {...props} type={type} className={`ui-button ui-button-${variant} ${className}`}
    disabled={disabled || busy} aria-busy={busy || undefined}>
    {busy && <LoaderCircle size={16} className="ui-spinner" aria-hidden="true" />}
    {busy && busyLabel ? busyLabel : children}
  </button>;
}