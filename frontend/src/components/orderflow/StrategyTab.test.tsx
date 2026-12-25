// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { FeedInstrument } from "../../api/orderflowFeed";
import { checkStrategy, getFlowConditions, getStrategyAlert, saveStrategyAlert, type CheckedBar, type StrategyAlert, type StrategyCheck } from "../../api/orderflowStrategy";
import { listStrategies, listVersions } from "../../api/strategies";
import type { StrategyDsl, StrategyVersion } from "../../api/types";
import { blankDsl } from "../../lib/strategyBuilder";
import { FLOW_METRICS } from "../../test/flowMetrics";
import { StrategyTab, type FlowPick } from "./StrategyTab";

vi.mock("../../api/orderflowStrategy", () => ({ checkStrategy: vi.fn(), getFlowConditions: vi.fn(), getStrategyAlert: vi.fn(), saveStrategyAlert: vi.fn() }));
vi.mock("../../api/strategies", () => ({ listStrategies: vi.fn(), listVersions: vi.fn() }));

const gold = { instrument_id: "binance_usdm:XAUUSDT", symbol: "XAUUSDT", base_asset: "XAU", quote_asset: "USDT", tick_size: "0.01" } as FeedInstrument;
const dsl: StrategyDsl = {
  ...blankDsl("Flow"), dsl_schema_version: "1.7",
  entry: { type: "group", op: "AND", conditions: [
    { type: "orderflow", metric: "delta", params: {}, op: ">", value: "5" },
    { type: "group", op: "OR", conditions: [{ type: "orderflow", metric: "data_whole", params: { minutes: 5 } }, { type: "compare", left: "close", op: ">", right: { const: "4000" } }] },
  ] },
  exit: { type: "group", op: "OR", conditions: [{ type: "orderflow", metric: "wall_distance", params: { side: "ASK", min_score: 0 }, op: "<", value: "1" }] },
};
const bar = (minute: number, more: Partial<CheckedBar> = {}): CheckedBar => ({
  time: `2026-12-25T10:0${minute}:00.000+00:00`, known: `2026-12-25T10:0${minute + 1}:00.000+00:00`, close: "4010.50", complete: true, in_session: true,
  long_entry: false, long_exit: false, short_entry: null, short_exit: null, ...more,
});
const bars = [bar(0), bar(1, { long_entry: true }), bar(2, { long_entry: true }), bar(3, { complete: false })];
const checked = (shown: string): StrategyCheck => ({
  strategy: { version_id: "v2", version: 2, name: "Flow", timeframe: "1m", dsl }, bars, shown,
  checks: [
    { path: "entry", met: false, value: null, other: null, why: "" },
    { path: "entry.conditions[0]", met: false, value: null, other: null, why: "trades are missing in this bar" },
    { path: "entry.conditions[1]", met: true, value: null, other: null, why: "" },
    { path: "entry.conditions[1].conditions[0]", met: false, value: "0", other: null, why: "" },
    { path: "entry.conditions[1].conditions[1]", met: true, value: "4010.50", other: "4000", why: "" },
    { path: "exit", met: false, value: null, other: null, why: "" },
    { path: "exit.conditions[0]", met: false, value: "2.31", other: null, why: "" },
  ],
});
const off: StrategyAlert = { version_id: null, version: null, name: null, checked: null, channels: [], throttle_seconds: 300, raised: [] };
const version = (n: number) => ({ id: `v${n}`, version_int: n, dsl_json: dsl, created_at: "" }) as unknown as StrategyVersion;

function Tab({ start = null, ...rest }: { start?: FlowPick | null; owner?: boolean; replay?: string }) {
  const [pick, setPick] = useState(start);
  return <StrategyTab instrument={gold} pick={pick} onPick={setPick} {...rest} />;
}
const picked = { strategyId: "s1", versionId: "v2" };
const cells = (name: string) => within(screen.getByRole("region", { name })).getAllByRole("row").slice(1).map((r) => [...r.querySelectorAll("td")].map((c) => c.textContent));

beforeEach(() => {
  vi.mocked(listStrategies).mockReset().mockResolvedValue([{ id: "s1", name: "Flow", description: "", created_at: "" }]);
  vi.mocked(listVersions).mockReset().mockResolvedValue([version(1), version(2)]);
  vi.mocked(getFlowConditions).mockReset().mockResolvedValue(FLOW_METRICS);
  vi.mocked(checkStrategy).mockReset().mockImplementation((_, choice) => Promise.resolve(checked(choice.at ?? bars[3].time)));
  vi.mocked(getStrategyAlert).mockReset().mockResolvedValue(off);
  vi.mocked(saveStrategyAlert).mockReset().mockImplementation((id) => Promise.resolve({ ...off, version_id: id, version: id === null ? null : 2, name: id === null ? null : "Flow" }));
});
afterEach(cleanup);

describe("Strategy check", () => {
  it("takes the newest version of the strategy picked and says every rule in words with its reading", async () => {
    render(<Tab />);
    fireEvent.change(await screen.findByLabelText("Strategy"), { target: { value: "s1" } });
    await screen.findByText("Delta is above 5 ounces");
    expect((screen.getByLabelText("Version") as HTMLSelectElement).value).toBe("v2");
    expect(vi.mocked(checkStrategy).mock.calls[0].slice(0, 2)).toEqual([gold.instrument_id, { versionId: "v2", bars: 60, at: null }]);
    expect(cells("Long entry rules")).toEqual([
      ["Delta is above 5 ounces", "Not known: trades are missing in this bar", "Not met"],
      ["Any of these", "", "Met"],
      ["Data is whole (5 minutes)", "No", "Not met"],
      ["Close price is above 4000", "4010.50 against 4000", "Met"],
    ]);
    expect(cells("Long exit rules")).toEqual([["Distance to the nearest wall (sell wall) is below 1 USDT", "2.31", "Not met"]]);
    expect(screen.getByText(/Trades are missing in this bar\. A rule/)).toBeTruthy();
    expect(screen.queryByRole("region", { name: "Short entry" })).toBeNull();
  });

  it("lists the bars at which rules came to hold and opens one of them", async () => {
    render(<Tab start={picked} />);
    await screen.findByText("4 bars of 1m, 1 with missing trades");
    const rows = cells("Bars at which rules came to hold");
    expect(rows).toHaveLength(1);
    expect(rows[0].slice(1, 3)).toEqual(["Long entry", "4,010.50"]);
    fireEvent.click(screen.getByRole("button", { name: /Show the bar/ }));
    await screen.findByRole("button", { name: "Back to the newest bar" });
    await waitFor(() => expect(vi.mocked(checkStrategy).mock.calls.some(([, c]) => c.at === bars[1].time)).toBe(true));
    // Once that bar has left the stretch the newest is shown again.
    vi.mocked(checkStrategy).mockResolvedValue(checked(bars[3].time));
    fireEvent.change(screen.getByLabelText("Bars back"), { target: { value: "120" } });
    await waitFor(() => expect(screen.queryByRole("button", { name: "Back to the newest bar" })).toBeNull());
  });

  it("shows a refusal and no old answer", async () => {
    vi.mocked(checkStrategy).mockRejectedValue(new Error("order flow is checked on bars of 1m to 60m"));
    render(<Tab start={picked} />);
    expect(await screen.findByText(/Could not check the strategy: order flow is checked on bars/)).toBeTruthy();
    expect(screen.queryByRole("region", { name: "Long entry" })).toBeNull();
  });

  it("lets the owner turn the alert on and off", async () => {
    render(<Tab start={picked} owner />);
    fireEvent.click(await screen.findByRole("button", { name: "Alert me for Flow v2" }));
    expect(await screen.findByText("Flow v2")).toBeTruthy();
    expect(saveStrategyAlert).toHaveBeenLastCalledWith("v2");
    fireEvent.click(screen.getByRole("button", { name: "Turn off" }));
    await waitFor(() => expect(saveStrategyAlert).toHaveBeenLastCalledWith(null));
  });

  it("gives a member no switch, and a replay no alert at all", async () => {
    const { unmount } = render(<Tab start={picked} />);
    expect(await screen.findByText("The owner sets this alert.")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Alert me/ })).toBeNull();
    unmount();
    render(<Tab start={picked} owner replay="r1" />);
    await screen.findByText("Delta is above 5 ounces");
    expect(screen.queryByRole("region", { name: "Strategy alert" })).toBeNull();
    expect(vi.mocked(checkStrategy).mock.lastCall?.[3]).toBe("r1");
  });

  it("says what to do without a strategy and promises nothing", async () => {
    vi.mocked(listStrategies).mockResolvedValue([]);
    render(<Tab />);
    expect(await screen.findByText(/No saved strategies yet/)).toBeTruthy();
    expect(document.body.textContent).toContain("nothing is bought or sold");
    expect(document.body.textContent).not.toMatch(/guarantee|prediction|signal to buy/i);
  });
});
