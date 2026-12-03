import { useCallback, useEffect, useState } from "react";
import { getMe, type AuthUser } from "../../api/auth";
import { getLiveStatus, type LiveStatus } from "../../api/connections";
import { getMarketStatus, type MarketStatus } from "../../api/market";
import { getRates, type RatesMeta } from "../../api/rates";
import { getGlobalKillSwitch, setGlobalKillSwitch } from "../../api/system";
import { STATUS_POLL_MS } from "../../lib/live";
import {
  initialView,
  isForexView,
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
import type { StrategyDsl } from "../../api/types";
import { BacktestsScreen } from "../BacktestsScreen";
import { AccountScreen } from "../AccountScreen";
import { AiSettings } from "../AiSettings";
import { AlertsPanel } from "../AlertsPanel";
import { Connections } from "../Connections";
import { DailySummary } from "../DailySummary";
import { FxBacktestScreen } from "../fx/FxBacktestScreen";
import { FxChartScreen } from "../fx/FxChartScreen";
import { FxToolsScreen } from "../fx/FxToolsScreen";
import { JournalScreen } from "../JournalScreen";
import { Mt5Screen } from "../Mt5Screen";
import { MarketCalendar } from "../MarketCalendar";
import { OptionChain } from "../OptionChain";
import { PaperPanel } from "../PaperPanel";
import { RatesScreen } from "../RatesScreen";
import { SignalsPage } from "../SignalsPage";
import { StrategyStudio } from "../StrategyStudio";
import { UsersScreen } from "../UsersScreen";
import { Mt5MarketsScreen } from "../mt5/Mt5MarketsScreen";
import { Mt5ApprovalBanner } from "../mt5/Mt5ApprovalBanner";
import { Mt5BotsScreen, type BotDraft } from "../mt5/Mt5BotsScreen";
import { TradingScreen } from "../TradingScreen";
import { BannerStack } from "./BannerStack";
import { Placeholder } from "./Placeholder";
import { Sidebar } from "./Sidebar";
import { TopBar } from "./TopBar";

type BacktestTarget = { strategyId: string; versionId: string };
type SweepDraft = { strategyId: string; dsl: StrategyDsl; label: string };

const RATES_DISMISSED_KEY = "algo.ratesBannerDismissed";
const MARKET_POLL_MS = 60_000;

function Screen({
  view,
  role,
  user,
  feed,
  rates,
  backtestTarget,
  optionHint,
  sweepDraft,
  onSweepDraftUsed,
  botDraft,
  onBotDraftUsed,
  onCreateBot,
  onUseSweepValues,
  onCalendarSaved,
  onOpen,
  onOpenBacktests,
  onUseInStrategy,
  onOptionHintUsed,
  onRatesChanged,
}: {
  view: ViewId;
  role: string | null;
  user: AuthUser | null;
  feed: LiveStatus | null;
  rates: RatesMeta | null;
  backtestTarget: BacktestTarget | null;
  optionHint: "CE" | "PE" | null;
  sweepDraft: SweepDraft | null;
  onSweepDraftUsed: () => void;
  botDraft: BotDraft | null;
  onBotDraftUsed: () => void;
  onCreateBot: (draft: BotDraft) => void;
  onUseSweepValues: (draft: SweepDraft) => void;
  onCalendarSaved: () => void;
  onOpen: (next: ViewId) => void;
  onOpenBacktests: (pick: BacktestTarget) => void;
  onUseInStrategy: (right: "CE" | "PE") => void;
  onOptionHintUsed: () => void;
  onRatesChanged: () => void;
}) {
  switch (view) {
    case "chart":
      return <TradingScreen role={role} />;
    case "chain":
      return <OptionChain onUseInStrategy={onUseInStrategy} />;
    case "strategies":
      return <StrategyStudio onOpenBacktests={onOpenBacktests} optionHint={optionHint} onOptionHintUsed={onOptionHintUsed} onOpenAiSettings={() => onOpen("ai")}
        sweepDraft={sweepDraft} onSweepDraftUsed={onSweepDraftUsed} onCreateBot={onCreateBot} />;
    case "backtests":
      return <BacktestsScreen target={backtestTarget} onDeploy={() => onOpen("deployments")} onOpenAiSettings={() => onOpen("ai")} onUseSweepValues={onUseSweepValues} />;
    case "deployments":
      return <PaperPanel role={role} feed={feed} rates={rates} />;
    case "journal":
      return <JournalScreen />;
    case "signals":
      return <SignalsPage onOpen={onOpen} />;
    case "users":
      return <UsersScreen role={role} meId={user?.id ?? null} />;
    case "account":
      return <AccountScreen user={user} />;
    case "ai":
      return <AiSettings />;
    case "rates":
      return <RatesScreen role={role} onChanged={onRatesChanged} />;
    case "summary":
      return <DailySummary />;
    case "fx-chart":
      return <FxChartScreen role={role} />;
    case "fx-tools":
      return <FxToolsScreen />;
    case "fx-backtest":
      return <FxBacktestScreen />;
    case "mt5":
      return <Mt5Screen />;
    case "mt5-markets":
      return <Mt5MarketsScreen userId={user?.id ?? null} />;
    case "mt5-bots":
      return <Mt5BotsScreen userId={user?.id ?? null} draft={botDraft} onDraftUsed={onBotDraftUsed} />;
    case "connections":
      return <Connections role={role} />;
    case "alerts":
      return (
        <div className="paper">
          <AlertsPanel role={role} />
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
  const [backtestTarget, setBacktestTarget] = useState<BacktestTarget | null>(null);
  const [optionHint, setOptionHint] = useState<"CE" | "PE" | null>(null);
  const [sweepDraft, setSweepDraft] = useState<SweepDraft | null>(null);
  const [botDraft, setBotDraft] = useState<BotDraft | null>(null);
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
          globalSim={isForexView(activeView)}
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
        <Mt5ApprovalBanner enabled={user !== null} />
        {actionError !== "" && (
          <p className="shell-error" role="alert">
            {actionError}
          </p>
        )}
        <main className="shell-content">
          <Screen
            view={activeView}
            role={role}
            user={user}
            feed={status}
            rates={rates}
            backtestTarget={backtestTarget}
            optionHint={optionHint}
            sweepDraft={sweepDraft}
            onSweepDraftUsed={() => setSweepDraft(null)}
            botDraft={botDraft}
            onBotDraftUsed={() => setBotDraft(null)}
            onCreateBot={(draft) => {
              setBotDraft(draft);
              open("mt5-bots");
            }}
            onUseSweepValues={(draft) => {
              setSweepDraft(draft);
              open("strategies");
            }}
            onCalendarSaved={refreshMarket}
            onOpen={open}
            onOpenBacktests={(pick) => {
              setBacktestTarget(pick);
              open("backtests");
            }}
            onUseInStrategy={(right) => {
              setOptionHint(right);
              open("strategies");
            }}
            onOptionHintUsed={() => setOptionHint(null)}
            onRatesChanged={() => getRates().then(setRates).catch(() => setRates(null))}
          />
        </main>
      </div>
    </div>
  );
}
