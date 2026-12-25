import { describe, expect, it } from "vitest";
import {
  LEGACY_VIEWS,
  MENU_ITEMS,
  SETTINGS_SECTIONS,
  connectionTabsFor,
  isViewId,
  legacyStoredPlace,
  loadMarket,
  marketKey,
  parsePlaceHash,
  placeForView,
  placeHash,
  redirectPlace,
  resolvePlace,
  saveMarket,
  tabsFor,
  type MarketId,
  type ViewId,
} from "./nav";

function memory(initial: Record<string, string> = {}) {
  const data = new Map(Object.entries(initial));
  return { getItem: (k: string) => data.get(k) ?? null, setItem: (k: string, v: string) => void data.set(k, v) };
}

describe("menu", () => {
  it("has the same ten pills in the same order for both markets, Home first", () => {
    expect(MENU_ITEMS.map((m) => m.label)).toEqual(["Home", "Markets", "Chart", "OrderFlow", "Strategies", "Backtests", "Automation", "Activity", "Tools", "Settings"]);
  });

  it.each<[MarketId, string, string[]]>([
    ["india", "markets", ["chain", "watchlist", "heatmap", "flow", "underlyings", "news"]],
    ["india", "orderflow", ["dom", "heatmap", "watch", "health"]],
    ["forex", "orderflow", ["overview", "heatmap", "footprint", "dom", "delta", "profile", "walls", "strategy", "replay", "analyst", "paper", "health"]],
    ["india", "automation", ["deployments", "signals"]],
    ["india", "activity", ["journal", "summary"]],
    ["forex", "backtests", ["fx", "tlb"]],
    ["forex", "activity", ["orders", "deals", "results"]],
    ["forex", "tools", ["calculators"]],
  ])("%s %s has its own tabs", (market, menu, ids) => {
    expect(tabsFor(market, menu as never, "owner").map((t) => t.id)).toEqual(ids);
  });

  it("shows the Users section to the owner only, in Settings", () => {
    expect(tabsFor("india", "settings", "owner").map((t) => t.id)).toEqual(SETTINGS_SECTIONS.map((s) => s.id));
    expect(tabsFor("forex", "settings", "owner").map((t) => t.id)).toEqual(["connections", "risk", "alerts", "users", "account"]);
    const member = tabsFor("forex", "settings", "member").map((t) => t.id);
    expect(member).not.toContain("users");
    expect(member).toEqual(["connections", "risk", "alerts", "account"]);
  });

  it("keeps each market's Settings to its own sections and connections", () => {
    expect(tabsFor("india", "settings", "owner").map((t) => t.id)).toContain("charges");
    expect(tabsFor("forex", "settings", "owner").map((t) => t.id)).not.toContain("charges");
    expect(connectionTabsFor("india").map((t) => t.id)).toEqual(["flattrade", "telegram", "ai"]);
    expect(connectionTabsFor("forex").map((t) => t.id)).toEqual(["mt5", "telegram", "ai"]);
    // A Forex address for an India-only part falls back to the first part of Forex Settings.
    expect(resolvePlace({ market: "forex", menu: "settings", tab: "charges" }, "owner").tab).toBe("connections");
    expect(resolvePlace({ market: "forex", menu: "settings", tab: "connections", sub: "flattrade" }, "owner").sub).toBe("mt5");
    expect(resolvePlace({ market: "india", menu: "settings", tab: "connections", sub: "mt5" }, "owner").sub).toBe("flattrade");
  });

  it("sends a member who opens the Users address to the first section", () => {
    expect(resolvePlace({ market: "india", menu: "settings", tab: "users" }, "member").tab).toBe("connections");
    expect(parsePlaceHash("#/settings/users", "india", "member")?.tab).toBe("connections");
    expect(parsePlaceHash("#/settings/users", "india", "owner")?.tab).toBe("users");
  });
});

describe("legacy screen ids", () => {
  const expected: Record<ViewId, string> = {
    chart: "#/india/chart",
    chain: "#/india/markets/chain",
    strategies: "#/forex/strategies",
    backtests: "#/india/backtests/runs",
    deployments: "#/india/automation/deployments",
    signals: "#/india/automation/signals",
    journal: "#/india/activity/journal",
    summary: "#/india/activity/summary",
    "fx-chart": "#/forex/chart",
    "fx-tools": "#/forex/tools/calculators",
    "fx-backtest": "#/forex/backtests/fx",
    mt5: "#/forex/settings/connections/mt5",
    "mt5-markets": "#/forex/markets/symbols",
    "mt5-bots": "#/forex/automation/bots",
    connections: "#/india/settings/connections/flattrade",
    rates: "#/india/settings/charges",
    ai: "#/forex/settings/connections/ai",
    alerts: "#/forex/settings/alerts",
    users: "#/forex/settings/users",
    account: "#/forex/settings/account",
  };

  it("maps every old id to its new address", () => {
    expect(Object.keys(LEGACY_VIEWS).sort()).toEqual(Object.keys(expected).sort());
    for (const id of Object.keys(expected) as ViewId[]) {
      expect(placeHash(placeForView(id, "forex", "owner"))).toBe(expected[id]);
    }
  });

  it("keeps shared screens on the market in use and switches market for market screens", () => {
    expect(placeForView("strategies", "india").market).toBe("india");
    expect(placeForView("strategies", "forex").market).toBe("forex");
    expect(placeForView("chain", "forex").market).toBe("india");
    expect(placeForView("mt5-bots", "india").market).toBe("forex");
  });

  it("reads old addresses and the stored view of the old shell", () => {
    expect(parsePlaceHash("#/journal", "forex", "owner")).toMatchObject({ market: "india", menu: "activity", tab: "journal" });
    expect(legacyStoredPlace(memory({ "algo.view": "mt5-bots" }), "india", "owner")).toMatchObject({ market: "forex", menu: "automation" });
    expect(legacyStoredPlace(memory({ "algo.view": "nonsense" }), "india", "owner")).toBeNull();
    expect(isViewId("fx-chart")).toBe(true);
    expect(isViewId("toString")).toBe(false);
  });
});

describe("addresses", () => {
  it("round-trips a place through its address", () => {
    for (const hash of ["#/india/markets/watchlist", "#/forex/backtests/tlb", "#/india/settings/risk", "#/india/settings/connections/telegram", "#/forex/settings/connections/mt5"]) {
      expect(placeHash(parsePlaceHash(hash, "india", "owner")!)).toBe(hash);
    }
  });

  it("reads an old Settings address on the market in use, and ignores unknown addresses", () => {
    expect(parsePlaceHash("#/settings/alerts", "forex", "owner")?.market).toBe("forex");
    expect(parsePlaceHash("#/settings/connections/telegram", "india", "owner")).toMatchObject({ market: "india", tab: "connections", sub: "telegram" });
    expect(parsePlaceHash("#/nowhere", "india", "owner")).toBeNull();
    expect(parsePlaceHash("", "india", "owner")).toBeNull();
  });

  it("opens India's Flattrade connections after the broker login redirect, from either market", () => {
    expect(placeHash(redirectPlace("?flattrade=ok")!)).toBe("#/india/settings/connections/flattrade");
    expect(redirectPlace("")).toBeNull();
  });
});

describe("remembered market", () => {
  it("is stored per signed-in user and defaults to India", () => {
    const store = memory();
    saveMarket(store, "u1", "forex");
    expect(loadMarket(store, "u1")).toBe("forex");
    expect(loadMarket(store, "u2")).toBe("india");
    expect(loadMarket(store, null)).toBe("india");
    expect(store.getItem(marketKey("u1"))).toBe("forex");
  });

  it("ignores a stored value that is not a market", () => {
    expect(loadMarket(memory({ [marketKey("u1")]: "crypto" }), "u1")).toBe("india");
  });
});