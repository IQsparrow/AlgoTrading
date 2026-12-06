import type { ViewId } from "../../lib/nav";
import type { Banner as BannerData } from "../../lib/shell";
import { Banner } from "../ui/Banner";

interface Props {
  banners: BannerData[];
  onOpen: (view: ViewId) => void;
  onDismiss: (id: BannerData["id"]) => void;
}

/** The shell shows one banner at most; selectBanners already chose it. */
export function BannerStack({ banners, onOpen, onDismiss }: Props) {
  const banner = banners[0];
  if (banner === undefined) return null;
  const action = banner.action;
  return (
    <div className="banner-stack">
      <Banner banner={banner} onAction={action ? () => onOpen(action.view) : undefined} onDismiss={() => onDismiss(banner.id)} />
    </div>
  );
}