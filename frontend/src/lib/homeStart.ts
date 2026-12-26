import type { HomeSummary } from "../api/home";
import type { HomeTarget } from "../components/HomeScreen";

export interface HomeStep { title: string; detail: string; action: string; target: HomeTarget; done: boolean }

export const homeStartKey = (userId: string, market: string): string => `algo.homeStart.v1.${userId}.${market}`;

/** The steps from nothing to a strategy that runs, for the market in use. */
export function startSteps(summary: HomeSummary, strategies: number | null): HomeStep[] {
  const build: HomeStep = { title: "Build a strategy", detail: "Start from a template, or set your own entry and exit rules.", action: "Open Strategies", target: "strategies", done: (strategies ?? 0) > 0 };
  const test: HomeStep = { title: "Test it on past data", detail: "A backtest shows how the rules would have traded.", action: "Open Backtests", target: "backtests", done: false };
  if (summary.market === "india") {
    return [
      build, test,
      { title: "Run it on paper", detail: "A deployment trades the rules with paper money, inside your risk limits.", action: "Open Automation", target: "automation", done: false },
      { title: "Connect your broker", detail: "Optional. Live prices need your Flattrade login; sample data works without it.", action: "Open Connections", target: "connections", done: false },
    ];
  }
  return [
    { title: "Connect an MT5 demo account", detail: "The bridge program in your terminal sends prices and the account here.", action: "Open Connections", target: "connections", done: Boolean(summary.connection_id) },
    build, test,
    { title: "Create a bot", detail: "A bot runs a saved strategy on one symbol of your demo account.", action: "Open Automation", target: "automation", done: false },
  ];
}
