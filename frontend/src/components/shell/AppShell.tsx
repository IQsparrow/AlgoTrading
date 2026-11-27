import { useCallback, useEffect, useState } from "react";
import { getMe, type AuthUser } from "../../api/auth";
import { getLiveStatus, type LiveStatus } from "../../api/connections";
import { getMarketStatus, type MarketStatus } from "../../api/market";
import { getRates, type RatesMeta } from "../../api/rates";
import { getGlobalKillSwitch, setGlobalKillSwitch } from "../../api/system";
import { STATUS_POLL_MS } from "../../lib/live";
import {
  initialView,
  loadFolded,
  navItem,
  resolveView,
  saveFolded,
  saveView,
  comingSoon,
  type ViewId,
} from "../../lib/nav";
import { errorText } from "../../lib/connections";
import { killSwitchConfirm, selectBanners, type Banner } from "../../lib/shell";
import { AlertsPanel } from "../AlertsPanel";
import { Connections } from "../Connections";
import { DailySummary } from "../DailySummary";
import { MarketCalendar } from "../MarketCalendar";
import { OptionChain } from "../OptionChain";
import { PaperPanel } from "../PaperPanel";
import { StrategyStudio } from "../StrategyStudio";
import { TradingScreen } from "../TradingScreen";
import { BannerStack } from "./BannerStack";
import { Placeholder } from "./Placeholder";
import { Sidebar } from "./Sidebar";
import { TopBar } from "./TopBar";

const RATES_DISMISSED_KEY = "algo.ratesBannerDismissed";
const MARKET_POLL_MS = 60_000;

function Screen({
  view,
  role,
  feed,
  rates,
  onCalendarSaved,
}: {
  view: ViewId;
  role: string | null;
  feed: LiveStatus | null;
  rates: RatesMeta | null;
  onCalendarSaved: () => void;
}) {
  switch (view) {
    case "chart":
      return <TradingScreen />;
    case "chain":
      return <OptionChain />;
    case "strategies":
      return <StrategyStudio />;
    case "deployments":
      return <PaperPanel role={role} feed={feed} rates={rates} />;
    case "summary":
      return <DailySummary />;
    case "connections":
      return <Connections />;
    case "alerts":
      return (
        <div className="paper">
          <AlertsPanel />
          <MarketCalendar role={role} onSaved={onCalendarSaved} />
        </div>
      );
    default:
      return <Placeholder title={navItem(view).label} text={comingSoon(view) ?? ""} />;
  }
}

/** Sidebar, top bar, banner stack and the active screen. */
export function AppShell({ onSignOut }: { onSignOut: () => void }) {
  const [view, setView] = useState<ViewId>(() => initialView(window.location.search, window.localStorage));
  const [folded, setFolded] = useState(() => loadFolded(window.localStorage));
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [user, setUser] = useState<AuthUser | null>(null);
  const [status, setStatus] = useState<LiveStatus | null>(null);
  const [statusFailed, setStatusFailed] = useState(false);
  const [killOn, setKillOn] = useState<boolean | null>(null);
  const [killBusy, setKillBusy] = useState(false);
  const [actionError, setActionError] = useState("");
  const [rates, setRates] = useState<RatesMeta | null>(null);
  const [ratesDismissed, setRatesDismissed] = useState(
    () => window.sessionStorage.getItem(RATES_DISMISSED_KEY) === "1",
  );
  const [market, setMarket] = useState<MarketStatus | null>(null);
  const [marketFailed, setMarketFailed] = useState(false);

  const role = user?.role ?? null;
  const activeView = resolveView(view, role ?? "owner");

  useEffect(() => {
    if (activeView !== view) {
      setView(activeView);
    }
  }, [activeView, view]);

  useEffect(() => saveView(window.localStorage, activeView), [activeView]);
  useEffect(() => saveFolded(window.localStorage, folded), [folded]);

  useEffect(() => {
    getMe()
      .then(setUser)
      .catch(() => setUser(null));
    getRates()
      .then(setRates)
      .catch(() => setRates(null));
  }, []);

  useEffect(() => {
    let active = true;
    const load = () => {
      getLiveStatus()
        .then((next) => {
          if (active) {
            setStatus(next);
            setStatusFailed(false);
          }
        })
        .catch(() => {
          if (active) {
            setStatus(null);
            setStatusFailed(true);
          }
        });
      getGlobalKillSwitch()
        .then((next) => active && setKillOn(next.enabled))
        .catch(() => undefined);
    };
    load();
    const timer = window.setInterval(load, STATUS_POLL_MS);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, []);

  const refreshMarket = useCallback(() => {
    getMarketStatus()
      .then((next) => {
        setMarket(next);
        setMarketFailed(false);
      })
      .catch(() => {
        setMarket(null);
        setMarketFailed(true);
      });
  }, []);

  useEffect(() => {
    refreshMarket();
    const timer = window.setInterval(refreshMarket, MARKET_POLL_MS);
    return () => window.clearInterval(timer);
  }, [refreshMarket]);

  useEffect(() => {
    if (!drawerOpen) {
      return;
    }
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setDrawerOpen(false);
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [drawerOpen]);

  const open = useCallback((next: ViewId) => {
    setView(next);
    setDrawerOpen(false);
  }, []);

  async function onToggleKillSwitch() {
    if (killOn === null || !window.confirm(killSwitchConfirm(!killOn))) {
      return;
    }
    setKillBusy(true);
    setActionError("");
    try {
      setKillOn((await setGlobalKillSwitch(!killOn)).enabled);
    } catch (err) {
      setActionError(errorText(err));
    } finally {
      setKillBusy(false);
    }
  }

  function onDismissBanner(id: Banner["id"]) {
    if (id === "rates") {
      window.sessionStorage.setItem(RATES_DISMISSED_KEY, "1");
      setRatesDismissed(true);
    }
  }

  const banners = selectBanners({ killSwitchOn: killOn === true, status, rates, ratesDismissed });

  return (
    <div className="shell">
      <Sidebar
        view={activeView}
        role={role}
        folded={folded}
        drawerOpen={drawerOpen}
        onSelect={open}
        onToggleFold={() => setFolded((value) => !value)}
        onCloseDrawer={() => setDrawerOpen(false)}
      />
      <div className="shell-main">
        <TopBar
          title={navItem(activeView).label}
          user={user}
          market={market}
          marketFailed={marketFailed}
          status={status}
          statusFailed={statusFailed}
          killSwitchOn={killOn}
          killSwitchBusy={killBusy}
          onToggleKillSwitch={() => void onToggleKillSwitch()}
          onOpenMenu={() => setDrawerOpen(true)}
          onOpen={open}
          onSignOut={onSignOut}
        />
        <BannerStack banners={banners} onOpen={open} onDismiss={onDismissBanner} />
        {actionError !== "" && (
          <p className="shell-error" role="alert">
            {actionError}
          </p>
        )}
        <main className="shell-content">
          <Screen view={activeView} role={role} feed={status} rates={rates} onCalendarSaved={refreshMarket} />
        </main>
      </div>
    </div>
  );
}
