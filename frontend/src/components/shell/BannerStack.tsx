import { Banner } from "../ui/Banner";
import type { Banner as BannerData } from "../../lib/shell";
import type { ViewId } from "../../lib/nav";

interface Props {
  banners: BannerData[];
  onOpen: (view: ViewId) => void;
  onDismiss: (id: BannerData["id"]) => void;
}

export function BannerStack({ banners, onOpen, onDismiss }: Props) {
  if (banners.length === 0) {
    return null;
  }
  return (
    <div className="banner-stack">
      {banners.map((banner) => {
        const action = banner.action;
        return (
          <Banner
            key={banner.id}
            banner={banner}
            onAction={action ? () => onOpen(action.view) : undefined}
            onDismiss={() => onDismiss(banner.id)}
          />
        );
      })}
    </div>
  );
}
