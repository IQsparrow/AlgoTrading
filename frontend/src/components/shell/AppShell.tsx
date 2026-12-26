import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { getMe, type AuthUser } from "../../api/auth";
import { getLiveStatus, type LiveStatus } from "../../api/connections";
import { getMarketStatus, type MarketStatus } from "../../api/market";
import { listMt5Connections, type Mt5Connection } from "../../api/mt5";
import { getRates, type RatesMeta } from "../../api/rates";
import { getGlobalKillSwitch, setGlobalKillSwitch } from "../../api/system";
import type { StrategyDsl } from "../../api/types";
import { errorText } from "../../lib/connections";
import { STATUS_POLL_MS } from "../../lib/live";
import { POLL_MS } from "../../lib/mt5";
import { parseChartHash, type ParsedRoute } from "../../lib/mt5Chart";
import { useSelectedConnection } from "../../lib/mt5Selected";
import {
  DEFAULT_PLACE, legacyStoredPlace, loadMarket, parsePlaceHash, placeForView, placeHash, placeOf, redirectPlace, resolvePlace, saveMarket, tabsFor,
  type MarketId, type MenuId, type Place, type ViewId,
} from "../../lib/nav";
import { errorsFor, killSwitchConfirm, selectBanners, type Banner, type BridgeState, type ShellErrorKey, type ShellErrors } from "../../lib/shell";
import { BacktestsScreen } from "../BacktestsScreen";
import { DailySummary } from "../DailySummary";
import { FxBacktestScreen } from "../fx/FxBacktestScreen";
import { FxChartScreen } from "../fx/FxChartScreen";
import { FxToolsScreen } from "../fx/FxToolsScreen";
import { JournalScreen } from "../JournalScreen";
import { ChargesCalculator } from "../ChargesCalculator";
import { OptionChain } from "../OptionChain";
import { PaperPanel } from "../PaperPanel";
import { SignalsPage } from "../SignalsPage";
import { StrategyStudio } from "../StrategyStudio";
import { TradingScreen } from "../TradingScreen";
import { openOnChart } from "../../lib/chartLayout";
import { MarketFlow } from "../MarketFlow";
import { IndiaFlowPanel } from "../india-orderflow/IndiaFlowPanel";
import { OrderFlowPanel } from "../orderflow/OrderFlowPanel";
import type { ReplayMoment } from "../orderflow/ReplayTab";
import type { FlowPick } from "../orderflow/StrategyTab";
import { MarketHeatmap } from "../MarketHeatmap";
import { UnderlyingsScreen } from "../UnderlyingsScreen";
import { Watchlist } from "../Watchlist";
import { Mt5ActivityScreen, type ActivityTab } from "../mt5/Mt5ActivityScreen";
import { Mt5BotsScreen, type BotDraft } from "../mt5/Mt5BotsScreen";
import { Mt5MarketsScreen } from "../mt5/Mt5MarketsScreen";
import { NewsScreen } from "../news/NewsScreen";
import { HomeScreen } from "../HomeScreen";
import { Tabs } from "../ui/Tabs";
import { ApprovalBell } from "./ApprovalBell";
import { BannerStack } from "./BannerStack";
import { HeaderBar } from "./HeaderBar";
import { SettingsScreen } from "./SettingsScreen";

type BacktestTarget = { strategyId: string; versionId: string };
type SweepDraft = { strategyId: string; dsl: StrategyDsl; label: string };

const RATES_DISMISSED_KEY = "algo.ratesBannerDismissed";
const MARKET_POLL_MS = 60_000;
const samePlace = (a: Place, b: Place) => a.market === b.market && a.menu === b.menu && a.tab === b.tab && a.sub === b.sub;

/** Until the user is known the role is unknown, so an owner-only address is kept as asked and resolved once the role arrives. */
const ROLE_UNKNOWN = "owner";

interface Address {
  place: Place;
  chart: ParsedRoute | null;
  /** False for a shared Settings address: it names no market, so the remembered one stays. */
  market: boolean;
}

/** Reads the address: a place of the shell, an old MT5 chart link, or nothing. */
function readAddress(market: MarketId, role: string | null): Address | null {
  const chart = parseChartHash(window.location.hash);
  if (chart !== null) return { place: placeOf("forex", "chart"), chart, market: true };
  const hash = window.location.hash.replace(/^#\/?/, "");
  const place = parsePlaceHash(window.location.hash, market, role ?? ROLE_UNKNOWN);
  return place === null ? null : { place, chart: null, market: !hash.startsWith("settings") };
}

function bridgeOf(connections: Mt5Connection[] | null, connection: Mt5Connection | null): BridgeState | null {
  if (connections === null) return null;
  if (connection === null) return { state: "none" };
  const state = connection.state === "online" ? "ok" : connection.state === "never_seen" ? "never_seen" : "offline";
  return { state, label: connection.label };
}

interface Drafts {
  /** Belongs to the side it was picked on, so a Forex strategy never opens in the Indian backtest. */
  backtestTarget: { side: MarketId; pick: BacktestTarget } | null;
  optionHint: "CE" | "PE" | null;
  sweepDraft: SweepDraft | null;
  botDraft: BotDraft | null;
  /** The strategy on the OrderFlow check; it stays chosen until another one is. */
  flowPick: FlowPick | null;
  flowMoment: ReplayMoment | null;
}

/** The header, the banner, and the screen for the market and menu in the address. */
export function AppShell({ onSignOut }: { onSignOut: () => void }) {
  const first = useRef(readAddress("india", null));
  const [market, setMarket] = useState<MarketId>(first.current?.place.market ?? "india");
  const [place, setPlace] = useState<Place>(first.current?.place ?? redirectPlace(window.location.search) ?? DEFAULT_PLACE("india"));
  const [chartRoute, setChartRoute] = useState<ParsedRoute | null>(first.current?.chart ?? null);
  const [user, setUser] = useState<AuthUser | null>(null);
  const [status, setStatus] = useState<LiveStatus | null>(null);
  const [statusFailed, setStatusFailed] = useState(false);
  const [killOn, setKillOn] = useState<boolean | null>(null);
  const [killBusy, setKillBusy] = useState(false);
  // Each shell message belongs to one market (or both) and clears itself once the same read works again.
  const [errors, setErrors] = useState<ShellErrors>({});
  const setError = useCallback((key: ShellErrorKey, text: string) => setErrors((current) => (current[key] === text ? current : { ...current, [key]: text })), []);
  const clearError = useCallback((key: ShellErrorKey) => setErrors((current) => {
    if (current[key] === undefined) return current;
    const next = { ...current };
    delete next[key];
    return next;
  }), []);
  const [rates, setRates] = useState<RatesMeta | null>(null);
  const [ratesDismissed, setRatesDismissed] = useState(() => window.sessionStorage.getItem(RATES_DISMISSED_KEY) === "1");
  const [drafts, setDrafts] = useState<Drafts>({ backtestTarget: null, optionHint: null, sweepDraft: null, botDraft: null, flowPick: null, flowMoment: null });
  const [exchange, setExchange] = useState<MarketStatus | null>(null);
  const [exchangeFailed, setExchangeFailed] = useState(false);
  const [connections, setConnections] = useState<Mt5Connection[] | null>(null);
  const [selectedWatch, setSelectedWatch] = useState<string | null>(null);
  const restored = useRef(false);
  const role = user?.role ?? null;

  const userId = user?.id ?? null;
  const remember = useCallback((next: MarketId) => {
    if (userId !== null) saveMarket(window.localStorage, userId, next);
  }, [userId]);

  const go = useCallback((next: Place, route: ParsedRoute | null = null) => {
    setPlace(next);
    setChartRoute(route);
    setMarket(next.market);
    remember(next.market);
    const hash = route === null ? placeHash(next) : window.location.hash;
    if (window.location.hash !== hash) window.location.hash = hash;
  }, [remember]);

  // Once the user is known: their remembered market, the address they came with, or where they left off before the new header.
  useEffect(() => {
    if (user === null || restored.current) return;
    restored.current = true;
    if (first.current !== null) {
      const saved = loadMarket(window.localStorage, user.id);
      const asked = first.current.market ? first.current.place : { ...first.current.place, market: saved };
      const next = resolvePlace(asked, user.role);
      setMarket(next.market);
      setPlace(next);
      saveMarket(window.localStorage, user.id, next.market);
      const hash = first.current.chart === null ? placeHash(next) : window.location.hash;
      if (window.location.hash !== hash) window.location.hash = hash;
      return;
    }
    const saved = loadMarket(window.localStorage, user.id);
    const target = redirectPlace(window.location.search) ?? legacyStoredPlace(window.localStorage, saved, user.role) ?? DEFAULT_PLACE(saved);
    setMarket(target.market);
    go(resolvePlace(target, user.role));
  }, [user, go]);

  useEffect(() => {
    const onHash = () => {
      const next = readAddress(market, role);
      if (next === null) return;
      const asked = role === null ? next.place : resolvePlace(next.place, role);
      setChartRoute(next.chart);
      // A shared Settings address names no market: the one in use stays, whatever it was when this listener was made.
      setPlace((current) => {
        const resolved = next.market ? asked : { ...asked, market: current.market };
        return samePlace(current, resolved) ? current : resolved;
      });
      if (next.market) {
        setMarket(asked.market);
        remember(asked.market);
      }
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, [market, role, remember]);

  const shown = useMemo(() => resolvePlace(place, role), [place, role]);

  function pickMarket(next: MarketId) {
    go(resolvePlace(placeOf(next, shown.menu, shown.tab, shown.sub), role));
  }
  const pickMenu = (menu: MenuId) => go(resolvePlace(placeOf(market, menu), role));
  const open = useCallback((view: ViewId) => go(placeForView(view, market, role)), [go, market, role]);

  useEffect(() => {
    getMe().then((me) => { setUser(me); clearError("account"); }).catch((err: unknown) => { setUser(null); setError("account", `Could not read your account: ${errorText(err)}`); });
    getRates().then((next) => { setRates(next); clearError("rates"); }).catch((err: unknown) => { setRates(null); setError("rates", `Could not read the rates status: ${errorText(err)}`); });
  }, [setError, clearError]);

  useEffect(() => {
    let active = true;
    const load = () => {
      getLiveStatus()
        .then((next) => { if (active) { setStatus(next); setStatusFailed(false); } })
        .catch(() => { if (active) { setStatus(null); setStatusFailed(true); } });
      getGlobalKillSwitch()
        .then((next) => { if (active) { setKillOn(next.enabled); clearError("kill"); } })
        .catch((err: unknown) => { if (active) setError("kill", `Could not read the kill switch: ${errorText(err)}`); });
    };
    load();
    const timer = window.setInterval(load, STATUS_POLL_MS);
    return () => { active = false; window.clearInterval(timer); };
  }, [setError, clearError]);

  const refreshExchange = useCallback(() => {
    getMarketStatus()
      .then((next) => { setExchange(next); setExchangeFailed(false); })
      .catch(() => { setExchange(null); setExchangeFailed(true); });
  }, []);
  useEffect(() => {
    refreshExchange();
    const timer = window.setInterval(refreshExchange, MARKET_POLL_MS);
    return () => window.clearInterval(timer);
  }, [refreshExchange]);

  const refreshConnections = useCallback(() => {
    listMt5Connections()
      .then((next) => { setConnections(next.items); clearError("mt5"); })
      .catch((err: unknown) => setError("mt5", `Could not read the MT5 connections: ${errorText(err)}`));
  }, [setError, clearError]);
  useEffect(() => {
    if (market !== "forex" || user === null) return;
    refreshConnections();
    const timer = window.setInterval(() => { if (document.visibilityState !== "hidden") refreshConnections(); }, POLL_MS);
    return () => window.clearInterval(timer);
  }, [market, user, refreshConnections]);

  const [pickedConnection] = useSelectedConnection(userId);
  const connection = useMemo(() => {
    if (connections === null) return null;
    return connections.find((c) => c.id === pickedConnection) ?? connections[0] ?? null;
  }, [connections, pickedConnection]);

  async function onToggleKillSwitch() {
    if (killOn === null || !window.confirm(killSwitchConfirm(!killOn))) return;
    setKillBusy(true);
    clearError("killAction");
    try {
      setKillOn((await setGlobalKillSwitch(!killOn)).enabled);
    } catch (err) {
      setError("killAction", errorText(err));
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

  const forex = market === "forex";
  const shellError = errorsFor(errors, market);
  const banners = selectBanners({
    market, killSwitchOn: forex ? connection?.kill_switch === true : killOn === true, status, bridge: forex ? bridgeOf(connections, connection) : null, rates, ratesDismissed,
  });
  const tabs = shown.menu === "settings" ? [] : tabsFor(market, shown.menu, role);
  const setDraft = (patch: Partial<Drafts>) => setDrafts((current) => ({ ...current, ...patch }));

  const backtestTarget = drafts.backtestTarget?.side === market ? drafts.backtestTarget.pick : null;

  function screen() {
    const { menu, tab } = shown;
    if (menu === "settings") {
      return <SettingsScreen place={shown} market={market} role={role} user={user} onPlace={go} onOpen={open} onRatesChanged={() => getRates().then((next) => { setRates(next); clearError("rates"); }).catch((err: unknown) => { setRates(null); setError("rates", `Could not read the rates status: ${errorText(err)}`); })} onCalendarSaved={refreshExchange} />;
    }
    if (menu === "strategies") {
      return (
        <StrategyStudio key={market}
          onOpenBacktests={(pick) => { setDraft({ backtestTarget: { side: market, pick } }); go(resolvePlace(placeOf(market, "backtests"), role)); }}
          optionHint={drafts.optionHint} onOptionHintUsed={() => setDraft({ optionHint: null })} onOpenAiSettings={() => open("ai")}
          sweepDraft={drafts.sweepDraft} onSweepDraftUsed={() => setDraft({ sweepDraft: null })}
          onCreateBot={forex ? (draft) => { setDraft({ botDraft: draft }); open("mt5-bots"); } : undefined}
          orderFlow={forex} onCheckOrderFlow={(flowPick) => { setDraft({ flowPick }); go(resolvePlace(placeOf(market, "orderflow", "strategy"), role)); }} />
      );
    }
    if (menu === "home") {
      return <HomeScreen market={market} userId={userId} onGo={(target) => {
        if (target === "markets") go(resolvePlace(placeOf(market, "markets", market === "india" ? "watchlist" : "symbols"), role));
        else if (target === "connections") go(placeOf(market, "settings", "connections", market === "india" ? "flattrade" : "mt5"));
        else go(resolvePlace(placeOf(market, target), role));
      }} />;
    }
    if (menu === "orderflow" && market === "india") return <IndiaFlowPanel role={role} tab={tab} onOpenConnections={() => go(placeOf("india", "settings", "connections", "flattrade"))} />;
    if (menu === "orderflow") return <OrderFlowPanel role={role} tab={tab} pick={drafts.flowPick} onPick={(flowPick) => setDraft({ flowPick })} onOpenAiSettings={() => open("ai")}
      moment={drafts.flowMoment} onReplay={(flowMoment) => { setDraft({ flowMoment }); go(resolvePlace(placeOf(market, "orderflow", "replay"), role)); }}
      onMomentUsed={() => setDraft({ flowMoment: null })} />;
    if (menu === "markets" && tab === "news") return <NewsScreen role={role} />;
    if (market === "india") {
      if (menu === "markets" && tab === "heatmap") return <MarketHeatmap role={role} onOpenChart={(instrument) => { openOnChart(window.localStorage, instrument); go(resolvePlace(placeOf("india", "chart"), role)); }} />;
      if (menu === "markets" && tab === "flow") return <MarketFlow role={role} />;
      if (menu === "markets") return tab === "underlyings" ? <UnderlyingsScreen /> : tab === "watchlist" ? <Watchlist selectedId={selectedWatch ?? ""} onSelect={(instrument) => setSelectedWatch(instrument.id)} liveQuotes session={status} /> : <OptionChain session={status} onUseInStrategy={(right) => { setDraft({ optionHint: right }); go(resolvePlace(placeOf("india", "strategies"), role)); }} />;
      if (menu === "chart") return <TradingScreen role={role} />;
      if (menu === "backtests") {
        return <BacktestsScreen target={backtestTarget} onDeploy={() => open("deployments")} onOpenAiSettings={() => open("ai")}
          onOpenStrategies={() => go(resolvePlace(placeOf("india", "strategies"), role))}
          onUseSweepValues={(draft) => { setDraft({ sweepDraft: draft }); go(resolvePlace(placeOf("india", "strategies"), role)); }} />;
      }
      if (menu === "automation") return tab === "signals" ? <SignalsPage onOpen={open} /> : <PaperPanel role={role} feed={status} rates={rates} onOpenRisk={() => go(placeOf(market, "settings", "risk"))} />;
      if (menu === "activity") return tab === "summary" ? <DailySummary /> : <JournalScreen />;
      return <ChargesCalculator onOpenRates={() => open("rates")} />;
    }
    if (menu === "markets") return <Mt5MarketsScreen userId={userId} />;
    if (menu === "chart") return <FxChartScreen role={role} initial={chartRoute} userId={userId} />;
    if (menu === "backtests") return tab === "tlb" ? <Mt5BotsScreen userId={userId} report /> : <FxBacktestScreen userId={userId} target={backtestTarget} onOpenStrategies={() => go(resolvePlace(placeOf("forex", "strategies"), role))} />;
    if (menu === "automation") return <Mt5BotsScreen userId={userId} draft={drafts.botDraft} onDraftUsed={() => setDraft({ botDraft: null })} />;
    if (menu === "activity") return <Mt5ActivityScreen userId={userId} tab={tab as ActivityTab} />;
    return <FxToolsScreen userId={userId} />;
  }

  return (
    <div className="shell">
      <HeaderBar
        market={market} menu={shown.menu} onMarket={pickMarket} onMenu={pickMenu} user={user}
        india={{ market: exchange, marketFailed: exchangeFailed, status, statusFailed }}
        connection={connection} connectionsLoaded={connections !== null}
        killSwitchOn={forex ? connection?.kill_switch === true : killOn} killSwitchBusy={killBusy}
        onToggleKillSwitch={() => void onToggleKillSwitch()} onConnectionChanged={refreshConnections}
        bell={forex ? <ApprovalBell enabled={user !== null} /> : null} onOpen={open} onSignOut={onSignOut}
      />
      <BannerStack banners={banners} onOpen={open} onDismiss={onDismissBanner} />
      {shellError !== "" && <p className="shell-error" role="alert">{shellError}</p>}
      <main className="shell-content">
        {tabs.length > 1 && (
          <Tabs label="Sections" items={tabs.map((t) => ({ id: t.id, label: t.label }))} value={shown.tab} onChange={(id) => go(resolvePlace(placeOf(market, shown.menu, id), role))} />
        )}
        {screen()}
      </main>
    </div>
  );
}