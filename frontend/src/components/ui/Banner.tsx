import { CircleAlert, Info, X } from "lucide-react";
import type { Banner as BannerData } from "../../lib/shell";
import { Button } from "./Button";

type Props = {
  onAction?: () => void;
  onDismiss?: () => void;
} & ({ banner: BannerData; tone?: never; text?: never; action?: never }
  | { banner?: never; tone: BannerData["tone"]; text: string; action?: { label: string; onClick: () => void } });

/** The shell banner (the `banner` prop) is full width and at most one shows. Anything else is a notice local to its panel. */
export function Banner({ banner, tone, text, action, onAction, onDismiss }: Props) {
  const variant = banner?.tone ?? tone;
  const actionLabel = banner?.action?.label ?? action?.label;
  const invoke = onAction ?? action?.onClick;
  return (
    <div
      className={`${banner ? "banner" : "banner notice"} banner-${variant}`}
      role={variant === "info" ? "status" : "alert"}
    >
      <span className="banner-icon" aria-hidden="true">
        {variant === "info" ? <Info size={16} /> : <CircleAlert size={16} />}
      </span>
      <span className="banner-text">{banner?.text ?? text}</span>
      {actionLabel && invoke && (
        <Button variant="ghost" onClick={invoke}>{actionLabel}</Button>
      )}
      {(banner ? banner.dismissible : true) && onDismiss && (
        <Button variant="ghost" onClick={onDismiss} aria-label="Dismiss" title="Dismiss">
          <X size={18} aria-hidden="true" />
        </Button>
      )}
    </div>
  );
}
