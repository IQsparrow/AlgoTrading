import type { ReactNode } from "react";

export type BadgeVariant =
  | "paper"
  | "live-paper"
  | "synthetic"
  | "real"
  | "review"
  | "reviewed"
  | "ai"
  | "owner"
  | "status";

/** One badge for every source, mode, rate and AI label (docs/25 §5). */
export function Badge({ variant, children }: { variant: BadgeVariant; children: ReactNode }) {
  return <span className={`badge badge-${variant}`}>{children}</span>;
}
