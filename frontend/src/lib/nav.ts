import { initialViewFor } from "./connections";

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

export type GroupId = "trade" | "build" | "run" | "forex" | "system";

export interface NavItem {
  id: ViewId;
  label: string;
  group: GroupId;
  /** One line shown on a "Coming soon" page. Empty when the screen exists. */
  comingSoon: string;
  ownerOnly: boolean;
}

export const GROUP_LABELS: Record<GroupId, string> = {
  trade: "Trade",
  build: "Build",
  run: "Run",
  forex: "Forex",
  system: "System",
};

export const NAV_ITEMS: readonly NavItem[] = [
  { id: "chart", label: "Chart", group: "trade", comingSoon: "", ownerOnly: false },
  { id: "chain", label: "Option chain", group: "trade", comingSoon: "", ownerOnly: false },
  { id: "strategies", label: "Strategies", group: "build", comingSoon: "", ownerOnly: false },
  {
    id: "backtests",
    label: "Backtests",
    group: "build",
    comingSoon: "",
    ownerOnly: false,
  },
  { id: "deployments", label: "Deployments", group: "run", comingSoon: "", ownerOnly: false },
  {
    id: "signals",
    label: "Signals",
    group: "run",
    comingSoon: "",
    ownerOnly: false,
  },
  {
    id: "journal",
    label: "Journal",
    group: "run",
    comingSoon: "",
    ownerOnly: false,
  },
  { id: "summary", label: "Daily summary", group: "run", comingSoon: "", ownerOnly: false },
  { id: "fx-chart", label: "Pairs and chart", group: "forex", comingSoon: "", ownerOnly: false },
  { id: "fx-tools", label: "Calculators", group: "forex", comingSoon: "", ownerOnly: false },
  { id: "fx-backtest", label: "Forex backtest", group: "forex", comingSoon: "", ownerOnly: false },
  { id: "mt5-markets", label: "Markets (MT5)", group: "forex", comingSoon: "", ownerOnly: false },
  { id: "mt5-bots", label: "Bots (MT5)", group: "forex", comingSoon: "", ownerOnly: false },
  { id: "mt5", label: "MT5", group: "forex", comingSoon: "", ownerOnly: false },
  { id: "connections", label: "Connections", group: "system", comingSoon: "", ownerOnly: false },
  {
    id: "rates",
    label: "Charges and margin",
    group: "system",
    comingSoon: "",
    ownerOnly: false,
  },
  {
    id: "ai",
    label: "AI",
    group: "system",
    comingSoon: "",
    ownerOnly: false,
  },
  { id: "alerts", label: "Alerts", group: "system", comingSoon: "", ownerOnly: false },
  {
    id: "users",
    label: "Users",
    group: "system",
    comingSoon: "",
    ownerOnly: true,
  },
  {
    id: "account",
    label: "Account",
    group: "system",
    comingSoon: "",
    ownerOnly: false,
  },
];

export const DEFAULT_VIEW: ViewId = "chart";
export const VIEW_KEY = "algo.view";
export const SIDEBAR_KEY = "algo.sidebar";

const GROUP_ORDER: GroupId[] = ["trade", "build", "run", "forex", "system"];

type ReadableStorage = Pick<Storage, "getItem">;
type WritableStorage = Pick<Storage, "setItem">;

export function navItem(id: ViewId): NavItem {
  return NAV_ITEMS.find((item) => item.id === id) ?? NAV_ITEMS[0];
}

export function isViewId(value: unknown): value is ViewId {
  return NAV_ITEMS.some((item) => item.id === value);
}

/** Members never see owner-only screens. */
export function visibleItems(role: string | null): NavItem[] {
  return NAV_ITEMS.filter((item) => !item.ownerOnly || role === "owner");
}

export function groupedNav(role: string | null): { group: GroupId; label: string; items: NavItem[] }[] {
  const items = visibleItems(role);
  return GROUP_ORDER.map((group) => ({
    group,
    label: GROUP_LABELS[group],
    items: items.filter((item) => item.group === group),
  })).filter((entry) => entry.items.length > 0);
}

/** The stored view, or the default when it is missing, unknown or no longer allowed. */
export function resolveView(raw: unknown, role: string | null): ViewId {
  if (!isViewId(raw)) {
    return DEFAULT_VIEW;
  }
  return visibleItems(role).some((item) => item.id === raw) ? raw : DEFAULT_VIEW;
}

export function loadView(storage: ReadableStorage): ViewId {
  return resolveView(storage.getItem(VIEW_KEY), "owner");
}

export function saveView(storage: WritableStorage, view: ViewId): void {
  storage.setItem(VIEW_KEY, view);
}

/** The broker login redirect opens Connections; otherwise the remembered view. */
export function initialView(search: string, storage: ReadableStorage): ViewId {
  return initialViewFor(search) ?? loadView(storage);
}

export function loadFolded(storage: ReadableStorage): boolean {
  return storage.getItem(SIDEBAR_KEY) === "folded";
}

export function saveFolded(storage: WritableStorage, folded: boolean): void {
  storage.setItem(SIDEBAR_KEY, folded ? "folded" : "open");
}

export function comingSoon(id: ViewId): string | null {
  const text = navItem(id).comingSoon;
  return text === "" ? null : text;
}

/** Forex simulation screens: the shell shows GLOBAL-SIM and Forex hours for them. The MT5 screen is a demo broker link, not a simulation. */
export function isForexView(id: ViewId): boolean {
  return navItem(id).group === "forex" && id !== "mt5" && id !== "mt5-markets" && id !== "mt5-bots";
}
