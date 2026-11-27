import { useCallback, useEffect, useState } from "react";
import { getMe, type AuthUser } from "../../api/auth";
import { getLiveStatus, type LiveStatus } from "../../api/connections";
import { listAccounts, listDeployments } from "../../api/paper";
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
import { killSwitchConfirm, modeBadge, selectBanners, type Banner } from "../../lib/shell";
import { AlertsPanel } from "../AlertsPanel";
import { Connections } from "../Connections";
import { DailySummary } from "../DailySummary";
import { OptionChain } from "../OptionChain";
import { PaperPanel } from "../PaperPanel";
import { StrategyStudio } from "../StrategyStudio";
import { TradingScreen } from "../TradingScreen";
import { BannerStack } from "./BannerStack";
import { Placeholder } from "./Placeholder";
import { Sidebar } from "./Sidebar";
import { TopBar } from "./TopBar";

const RATES_DISMISSED_KEY = "algo.ratesBannerDismissed";
const DEPLOYMENT_POLL_MS = 30_000;

function Screen({ view }: { view: ViewId }) {
  switch (view) {
    case "chart":
      return <TradingScreen />;
    case "chain":
      return <OptionChain />;
    case "strategies":
      return <StrategyStudio />;
    case "deployments":
      return <PaperPanel />;
    case "summary":
      return <DailySummary />;
    case "connections":
      return <Connections />;
    case "alerts":
      return (
        <div className="paper">
          <AlertsPanel />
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
  const [deployments, setDeployments] = useState<{ mode: string; enabled: boolean }[]>([]);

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

  useEffect(() => {
    let active = true;
    const load = () => {
      listAccounts()
        .then((accounts) => Promise.all(accounts.map((a) => listDeployments(a.id))))
        .then((lists) => active && setDeployments(lists.flat()))
        .catch(() => undefined);
    };
    load();
    const timer = window.setInterval(load, DEPLOYMENT_POLL_MS);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, []);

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
          mode={modeBadge(deployments)}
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
          <Screen view={activeView} />
        </main>
      </div>
    </div>
  );
}
