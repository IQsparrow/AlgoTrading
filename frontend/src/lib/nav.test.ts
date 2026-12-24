import { describe, expect, it } from "vitest";
import {
  LEGACY_VIEWS,
  MENU_ITEMS,
  SETTINGS_SECTIONS,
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
  it("has the same nine pills in the same order for both markets, Home first", () => {
    expect(MENU_ITEMS.map((m) => m.label)).toEqual(["Home", "Markets", "Chart", "Strategies", "Backtests", "Automation", "Activity", "Tools", "Settings"]);
  });

  it.each<[MarketId, string, string[]]>([
    ["india", "markets", ["chain", "watchlist", "heatmap", "underlyings"]],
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
    const member = tabsFor("forex", "settings", "member").map((t) => t.id);
    expect(member).not.toContain("users");
    expect(member).toEqual(["connections", "risk", "charges", "alerts", "account"]);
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
    mt5: "#/settings/connections/mt5",
    "mt5-markets": "#/forex/markets/symbols",
    "mt5-bots": "#/forex/automation/bots",
    connections: "#/settings/connections/flattrade",
    rates: "#/settings/charges",
    ai: "#/settings/connections/ai",
    alerts: "#/settings/alerts",
    users: "#/settings/users",
    account: "#/settings/account",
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
    for (const hash of ["#/india/markets/watchlist", "#/forex/backtests/tlb", "#/settings/risk", "#/settings/connections/telegram"]) {
      expect(placeHash(parsePlaceHash(hash, "india", "owner")!)).toBe(hash);
    }
  });

  it("keeps the remembered market for Settings and ignores unknown addresses", () => {
    expect(parsePlaceHash("#/settings/alerts", "forex", "owner")?.market).toBe("forex");
    expect(parsePlaceHash("#/nowhere", "india", "owner")).toBeNull();
    expect(parsePlaceHash("", "india", "owner")).toBeNull();
  });

  it("opens Flattrade connections after the broker login redirect", () => {
    expect(placeHash(redirectPlace("?flattrade=ok", "forex")!)).toBe("#/settings/connections/flattrade");
    expect(redirectPlace("", "india")).toBeNull();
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