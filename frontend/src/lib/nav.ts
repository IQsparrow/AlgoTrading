import { initialViewFor } from "./connections";

/** Screen ids from before the two-row header. Screens, banners and stored views still use them; each maps to a place below. */
export type ViewId =
  | "chart"
  | "chain"
  | "strategies"
  | "backtests"
  | "deployments"
  | "signals"
  | "journal"
  | "summary"
  | "fx-chart"
  | "fx-tools"
  | "fx-backtest"
  | "mt5"
  | "mt5-markets"
  | "mt5-bots"
  | "connections"
  | "rates"
  | "ai"
  | "alerts"
  | "users"
  | "account";

export type MarketId = "india" | "forex";
export type MenuId = "home" | "markets" | "chart" | "orderflow" | "strategies" | "backtests" | "automation" | "activity" | "tools" | "settings";

export interface Place {
  market: MarketId;
  menu: MenuId;
  /** The tab inside the menu item, or the Settings section. Empty when the menu item has one screen. */
  tab: string;
  /** The tab inside a Settings section (Connections: flattrade, mt5, telegram, ai). */
  sub: string;
}

export interface TabSpec {
  id: string;
  label: string;
  ownerOnly?: boolean;
  /** Settings only: the one market this belongs to. Absent means both markets show it. */
  market?: MarketId;
}

export const MARKETS: readonly { id: MarketId; label: string }[] = [
  { id: "india", label: "India" },
  { id: "forex", label: "Forex" },
];

/** The same ten pills for both markets; Home is the first screen of each (UX-1b). */
export const MENU_ITEMS: readonly { id: MenuId; label: string }[] = [
  { id: "home", label: "Home" },
  { id: "markets", label: "Markets" },
  { id: "chart", label: "Chart" },
  { id: "orderflow", label: "OrderFlow" },
  { id: "strategies", label: "Strategies" },
  { id: "backtests", label: "Backtests" },
  { id: "automation", label: "Automation" },
  { id: "activity", label: "Activity" },
  { id: "tools", label: "Tools" },
  { id: "settings", label: "Settings" },
];

export const SETTINGS_SECTIONS: readonly TabSpec[] = [
  { id: "connections", label: "Connections" },
  { id: "risk", label: "Risk limits" },
  { id: "charges", label: "Charges and margin", market: "india" },
  { id: "alerts", label: "Alerts and reminders" },
  { id: "users", label: "Users", ownerOnly: true },
  { id: "account", label: "Account" },
];

export const CONNECTION_TABS: readonly TabSpec[] = [
  { id: "flattrade", label: "Brokers", market: "india" }, // Flattrade and Upstox; the id stays for old addresses
  { id: "mt5", label: "MT5", market: "forex" },
  { id: "telegram", label: "Telegram" },
  { id: "ai", label: "AI" },
];

const inMarket = (market: MarketId) => (tab: TabSpec) => tab.market === undefined || tab.market === market;

/** The connection tabs one market shows: India never lists MT5, Forex never lists Flattrade. Telegram and AI are in both. */
export function connectionTabsFor(market: MarketId): TabSpec[] {
  return CONNECTION_TABS.filter(inMarket(market));
}

/** The gold OrderFlow, under Forex only. A tab is added when its phase is built (docs/orderflow). */
const ORDERFLOW_TABS: readonly TabSpec[] = [
  { id: "overview", label: "Overview" },
  { id: "heatmap", label: "Heatmap" },
  { id: "footprint", label: "Footprint" },
  { id: "dom", label: "DOM" },
  { id: "delta", label: "Delta and CVD" },
  { id: "profile", label: "Volume profile" },
  { id: "walls", label: "Walls and gaps" },
  { id: "strategy", label: "Strategy check" },
  { id: "replay", label: "Replay" },
  { id: "analyst", label: "AI analyst" },
  { id: "paper", label: "Paper trading" },
  { id: "health", label: "Data health" },
];

const TABS: Record<string, readonly TabSpec[]> = {
  "india.markets": [
    { id: "chain", label: "Option chain" },
    { id: "watchlist", label: "Watchlist" },
    { id: "heatmap", label: "Heatmap" },
    { id: "flow", label: "Depth and flow" },
    { id: "underlyings", label: "Underlyings" },
    { id: "news", label: "News" },
  ],
  // Its own feed and its own tabs, never the gold ones. A tab is added when its phase is built (docs/indian-orderflow).
  "india.orderflow": [{ id: "dom", label: "DOM" }, { id: "heatmap", label: "Heatmap" }, { id: "watch", label: "Watch list" }, { id: "health", label: "Feed health" }],
  "forex.orderflow": ORDERFLOW_TABS,
  "forex.markets": [{ id: "symbols", label: "Broker symbols" }, { id: "news", label: "News" }],
  "india.backtests": [{ id: "runs", label: "Backtests" }],
  "forex.backtests": [
    { id: "fx", label: "Forex backtest" },
    { id: "tlb", label: "Trendline Breaker report" },
  ],
  "india.automation": [
    { id: "deployments", label: "Deployments" },
    { id: "signals", label: "Signals" },
  ],
  "forex.automation": [{ id: "bots", label: "Bots" }],
  "india.activity": [
    { id: "journal", label: "Journal" },
    { id: "summary", label: "Daily summary" },
  ],
  "forex.activity": [
    { id: "orders", label: "Orders log" },
    { id: "deals", label: "Deals" },
    { id: "results", label: "Bot results" },
  ],
  "india.tools": [{ id: "charges", label: "Charges calculator" }],
  "forex.tools": [{ id: "calculators", label: "Calculators" }],
};

export const DEFAULT_MARKET: MarketId = "india";
export const VIEW_KEY = "algo.view";
export const marketKey = (userId: string): string => `algo.market.v1.${userId}`;

type ReadableStorage = Pick<Storage, "getItem">;
type WritableStorage = Pick<Storage, "setItem">;

export function isMarketId(value: unknown): value is MarketId {
  return value === "india" || value === "forex";
}

export function isMenuId(value: unknown): value is MenuId {
  return MENU_ITEMS.some((item) => item.id === value);
}

/** Tabs a menu item shows: the market's own Settings sections for Settings, otherwise the market's own tabs. */
export function tabsFor(market: MarketId, menu: MenuId, role: string | null): TabSpec[] {
  const list = menu === "settings" ? SETTINGS_SECTIONS.filter(inMarket(market)) : TABS[`${market}.${menu}`] ?? [];
  return list.filter((tab) => tab.ownerOnly !== true || role === "owner");
}

/** A place with every missing or no-longer-allowed part replaced by its default. */
export function resolvePlace(place: Partial<Place> & { menu: MenuId; market: MarketId }, role: string | null): Place {
  const tabs = tabsFor(place.market, place.menu, role);
  const tab = tabs.some((entry) => entry.id === place.tab) ? (place.tab as string) : tabs[0]?.id ?? "";
  let sub = "";
  if (place.menu === "settings" && tab === "connections") {
    const subs = connectionTabsFor(place.market);
    sub = subs.some((entry) => entry.id === place.sub) ? (place.sub as string) : subs[0].id;
  }
  return { market: place.market, menu: place.menu, tab, sub };
}

export const placeOf = (market: MarketId, menu: MenuId, tab = "", sub = ""): Place => ({ market, menu, tab, sub });

/** Where each old screen id lives now. `market` is empty for shared screens: they stay on the market in use. */
export const LEGACY_VIEWS: Record<ViewId, { market: MarketId | null; menu: MenuId; tab: string; sub: string }> = {
  chart: { market: "india", menu: "chart", tab: "", sub: "" },
  chain: { market: "india", menu: "markets", tab: "chain", sub: "" },
  strategies: { market: null, menu: "strategies", tab: "", sub: "" },
  backtests: { market: "india", menu: "backtests", tab: "runs", sub: "" },
  deployments: { market: "india", menu: "automation", tab: "deployments", sub: "" },
  signals: { market: "india", menu: "automation", tab: "signals", sub: "" },
  journal: { market: "india", menu: "activity", tab: "journal", sub: "" },
  summary: { market: "india", menu: "activity", tab: "summary", sub: "" },
  "fx-chart": { market: "forex", menu: "chart", tab: "", sub: "" },
  "fx-tools": { market: "forex", menu: "tools", tab: "calculators", sub: "" },
  "fx-backtest": { market: "forex", menu: "backtests", tab: "fx", sub: "" },
  mt5: { market: "forex", menu: "settings", tab: "connections", sub: "mt5" },
  "mt5-markets": { market: "forex", menu: "markets", tab: "symbols", sub: "" },
  "mt5-bots": { market: "forex", menu: "automation", tab: "bots", sub: "" },
  connections: { market: "india", menu: "settings", tab: "connections", sub: "flattrade" },
  rates: { market: "india", menu: "settings", tab: "charges", sub: "" },
  ai: { market: null, menu: "settings", tab: "connections", sub: "ai" },
  alerts: { market: null, menu: "settings", tab: "alerts", sub: "" },
  users: { market: null, menu: "settings", tab: "users", sub: "" },
  account: { market: null, menu: "settings", tab: "account", sub: "" },
};

export function isViewId(value: unknown): value is ViewId {
  return typeof value === "string" && Object.prototype.hasOwnProperty.call(LEGACY_VIEWS, value);
}

/** The place an old screen id opens. Opening a screen of the other market switches the market. */
export function placeForView(id: ViewId, currentMarket: MarketId, role: string | null = "owner"): Place {
  const target = LEGACY_VIEWS[id];
  return resolvePlace({ market: target.market ?? currentMarket, menu: target.menu, tab: target.tab, sub: target.sub }, role);
}

/** The address of a place. Every screen, Settings included, names its market (#/india/settings/...). */
export function placeHash(place: Place): string {
  const parts: string[] = [place.market, place.menu];
  if (place.tab !== "") parts.push(place.tab);
  if (place.sub !== "") parts.push(place.sub);
  return `#/${parts.join("/")}`;
}

/** An address back to a place, or null when it is not one of ours. The MT5 chart address is handled by the chart route. */
export function parsePlaceHash(hash: string, market: MarketId, role: string | null): Place | null {
  const parts = hash.replace(/^#\/?/, "").split("?")[0].split("/").filter((p) => p !== "");
  if (parts.length === 0) return null;
  // Older address without a market: Settings of the market in use.
  if (parts[0] === "settings") return resolvePlace({ market, menu: "settings", tab: parts[1] ?? "", sub: parts[2] ?? "" }, role);
  if (isMarketId(parts[0]) && isMenuId(parts[1])) {
    return resolvePlace({ market: parts[0], menu: parts[1], tab: parts[2] ?? "", sub: parts[1] === "settings" ? parts[3] ?? "" : "" }, role);
  }
  if (isViewId(parts[0])) return placeForView(parts[0], market, role);
  return null;
}

export function loadMarket(storage: ReadableStorage, userId: string | null): MarketId {
  if (userId === null) return DEFAULT_MARKET;
  const raw = storage.getItem(marketKey(userId));
  return isMarketId(raw) ? raw : DEFAULT_MARKET;
}

/** Only the choice of market is remembered, per signed-in user. It is not secret. */
export function saveMarket(storage: WritableStorage, userId: string, market: MarketId): void {
  storage.setItem(marketKey(userId), market);
}

/** The old stored view, used once to land where the user left off before the new header. */
export function legacyStoredPlace(storage: ReadableStorage, market: MarketId, role: string | null): Place | null {
  const raw = storage.getItem(VIEW_KEY);
  return isViewId(raw) ? placeForView(raw, market, role) : null;
}

/** The broker login redirect opens Settings > Connections > Brokers. */
export function redirectPlace(search: string): Place | null {
  // Flattrade lives in India's Settings, whatever market was in use when the login started.
  return initialViewFor(search) === null ? null : placeOf("india", "settings", "connections", "flattrade");
}

export const DEFAULT_PLACE = (market: MarketId): Place => placeOf(market, "home");