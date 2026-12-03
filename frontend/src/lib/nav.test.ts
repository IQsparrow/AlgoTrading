import { describe, expect, it } from "vitest";
import {
  DEFAULT_VIEW,
  NAV_ITEMS,
  SIDEBAR_KEY,
  VIEW_KEY,
  comingSoon,
  groupedNav,
  initialView,
  isForexView,
  loadFolded,
  loadView,
  resolveView,
  saveFolded,
  saveView,
  visibleItems,
} from "./nav";

function fakeStorage(initial: Record<string, string> = {}) {
  const data = { ...initial };
  return {
    data,
    getItem: (key: string) => data[key] ?? null,
    setItem: (key: string, value: string) => {
      data[key] = value;
    },
  };
}

describe("navigation groups", () => {
  it("lists the groups in order with the screens docs/25 names", () => {
    const groups = groupedNav("owner");
    expect(groups.map((g) => g.label)).toEqual(["Trade", "Build", "Run", "Forex", "System"]);
    expect(groups.map((g) => g.items.map((i) => i.label))).toEqual([
      ["Chart", "Option chain"],
      ["Strategies", "Backtests"],
      ["Deployments", "Signals", "Journal", "Daily summary"],
      ["Pairs and chart", "Calculators", "Forex backtest", "Markets (MT5)", "Bots (MT5)", "MT5"],
      ["Connections", "Charges and margin", "AI", "Alerts", "Users", "Account"],
    ]);
  });

  it("hides owner-only screens from members", () => {
    expect(visibleItems("member").some((i) => i.id === "users")).toBe(false);
    expect(visibleItems("owner").some((i) => i.id === "users")).toBe(true);
    expect(visibleItems(null).some((i) => i.id === "users")).toBe(false);
  });

  it("marks only the Forex simulation screens as Forex views; MT5 is in the group but not a simulation", () => {
    expect(NAV_ITEMS.filter((i) => isForexView(i.id)).map((i) => i.id)).toEqual(["fx-chart", "fx-tools", "fx-backtest"]);
  });

  it("has unique ids", () => {
    expect(new Set(NAV_ITEMS.map((i) => i.id)).size).toBe(NAV_ITEMS.length);
  });
});

describe("remembered view", () => {
  it("falls back to the default for nothing, junk or a screen the role cannot see", () => {
    expect(resolveView(null, "owner")).toBe(DEFAULT_VIEW);
    expect(resolveView("nope", "owner")).toBe(DEFAULT_VIEW);
    expect(resolveView("users", "member")).toBe(DEFAULT_VIEW);
    expect(resolveView("users", "owner")).toBe("users");
  });

  it("saves and loads the last view", () => {
    const storage = fakeStorage();
    expect(loadView(storage)).toBe("chart");
    saveView(storage, "deployments");
    expect(storage.data[VIEW_KEY]).toBe("deployments");
    expect(loadView(storage)).toBe("deployments");
  });

  it("opens Connections after the broker login redirect, otherwise the stored view", () => {
    const storage = fakeStorage({ [VIEW_KEY]: "summary" });
    expect(initialView("?flattrade=connected", storage)).toBe("connections");
    expect(initialView("", storage)).toBe("summary");
  });

  it("remembers whether the sidebar is folded", () => {
    const storage = fakeStorage();
    expect(loadFolded(storage)).toBe(false);
    saveFolded(storage, true);
    expect(storage.data[SIDEBAR_KEY]).toBe("folded");
    expect(loadFolded(storage)).toBe(true);
    saveFolded(storage, false);
    expect(loadFolded(storage)).toBe(false);
  });
});

describe("coming soon", () => {
  it("has text only for screens that do not exist yet", () => {
    expect(comingSoon("chart")).toBeNull();
    expect(comingSoon("connections")).toBeNull();
    expect(comingSoon("journal")).toBeNull();
    expect(comingSoon("signals")).toBeNull();
    expect(comingSoon("rates")).toBeNull();
  });
});
