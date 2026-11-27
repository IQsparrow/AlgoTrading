import type { Banner as BannerData } from "../../lib/shell";

interface Props {
  banner: BannerData;
  onAction?: () => void;
  onDismiss?: () => void;
}

const ICON: Record<BannerData["tone"], string> = { danger: "!", warn: "!", info: "i" };

/** Full-width banner: icon, text, optional action and dismiss. */
export function Banner({ banner, onAction, onDismiss }: Props) {
  return (
    <div
      className={`banner banner-${banner.tone}`}
      role={banner.tone === "info" ? "status" : "alert"}
    >
      <span className="banner-icon" aria-hidden="true">
        {ICON[banner.tone]}
      </span>
      <span className="banner-text">{banner.text}</span>
      {banner.action !== undefined && onAction !== undefined && (
        <button type="button" className="btn-ghost" onClick={onAction}>
          {banner.action.label}
        </button>
      )}
      {banner.dismissible && onDismiss !== undefined && (
        <button type="button" className="btn-ghost" onClick={onDismiss} aria-label="Dismiss">
          Dismiss
        </button>
      )}
    </div>
  );
}
