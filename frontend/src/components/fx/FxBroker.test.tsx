/** @vitest-environment jsdom */
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as mt5 from "../../api/mt5";
import type { Mt5Connection, Mt5Symbol } from "../../api/mt5";
import * as fx from "../../api/fx";
import type { FxPair } from "../../api/fx";
import * as strategies from "../../api/strategies";
import type { StrategyVersion } from "../../api/types";
import { FxBacktestScreen } from "./FxBacktestScreen";
import { FxChartScreen } from "./FxChartScreen";
import { FxToolsScreen } from "./FxToolsScreen";

vi.mock("../../api/mt5", () => ({ listMt5Connections: vi.fn(), getMt5Symbol: vi.fn(), getMt5Quotes: vi.fn(), listMt5Series: vi.fn() }));
vi.mock("../../api/fx", () => ({
  listFxPairs: vi.fn().mockResolvedValue({ badge: "GLOBAL-SIM", data_sources: [], items: [] }), seedFxPairs: vi.fn(), getFxMarket: vi.fn().mockResolvedValue(null),
  sizeFxPosition: vi.fn(), estimateFxCosts: vi.fn(), listFxCandles: vi.fn(), createFxBacktest: vi.fn(), getFxReport: vi.fn(),
}));
vi.mock("../../api/strategies", () => ({ listStrategies: vi.fn().mockResolvedValue([]), listVersions: vi.fn().mockResolvedValue([]) }));
vi.mock("../mt5/Mt5ChartWorkspace", () => ({
  Mt5ChartWorkspace: (props: { route: { connection: string }; embedded?: boolean }) => <div data-testid="workspace" data-connection={props.route.connection} data-embedded={String(props.embedded)} />,
}));
vi.mock("../mt5/Mt5SymbolSearch", () => ({
  SymbolSearch: (props: { onPick: (name: string) => void }) => <button type="button" onClick={() => props.onPick("XAUUSD.m")}>Pick gold</button>,
}));

const gold = {
  name: "XAUUSD.m", point: "0.01", tick_size: "0.01", tick_value: "1.00000000", volume_min: "0.01000000", volume_max: "100.00000000", volume_step: "0.01000000",
  contract_size: "100", swap_mode: 1, swap_long: "-71.04", swap_short: "-84.12", currency_base: "XAU", currency_margin: "USD",
} as Mt5Symbol;

const conn = (id: string, label: string, over: Partial<Mt5Connection> = {}): Mt5Connection => ({
  id, label, state: "online", last_seen_at: "", bridge_version: "0.2.0", is_demo: true,
  account: { login: "1", server: "S", currency: "USD", trade_mode: "demo", leverage: 500, balance: "10000.00", equity: "10000.00" },
  terminal: { build: 1, connected: true, trade_allowed: true, company: "c" }, quote: null, orders_allowed: false, orders_note: "", created_at: "",
  server_utc_offset_seconds: 7200, symbols_count: 1, symbols_synced_at: null, watch_count: 0, deals_total: 0, ...over,
});

beforeEach(() => {
  vi.mocked(mt5.listMt5Connections).mockResolvedValue({ items: [conn("c1", "Demo A"), conn("c2", "Demo B")] });
  vi.mocked(mt5.getMt5Symbol).mockResolvedValue(gold);
  vi.mocked(mt5.listMt5Series).mockResolvedValue({ items: [] });
  vi.mocked(mt5.getMt5Quotes).mockResolvedValue({ items: [{ symbol: "XAUUSD.m", bid: "3665.00", ask: "3665.26", time_msc: 1, digits: 2, age_ms: 500 }] });
});
afterEach(() => { cleanup(); vi.clearAllMocks(); });

describe("Forex screens with a broker connection", () => {
  it("chart: shows the broker workspace first and labels the built-in pairs as an offline sample", async () => {
    render(<FxChartScreen role="member" />);
    const workspace = await screen.findByTestId("workspace");
    expect(workspace.dataset.connection).toBe("c1");
    expect(workspace.dataset.embedded).toBe("true");
    fireEvent.click(screen.getByRole("button", { name: /Offline sample/ }));
    expect(screen.getByText(/Offline sample: the seven built-in pairs use synthetic prices/)).toBeTruthy();
    expect(screen.queryByTestId("workspace")).toBeNull();
  });

  it("chart: the enclosing labels follow the source, real broker data is not called a simulation, the sample is", async () => {
    render(<FxChartScreen role="member" />);
    await screen.findByTestId("workspace");
    expect(screen.getByRole("heading", { name: "Forex chart" })).toBeTruthy();
    expect(screen.queryByText("GLOBAL-SIM")).toBeNull();
    expect(screen.queryByText(/Simulation only/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /Offline sample/ }));
    expect(screen.getByRole("heading", { name: /offline sample/ })).toBeTruthy();
    expect(screen.getAllByText(/Simulation only/).length).toBeGreaterThan(0);
  });

  it("chart: switches the connection", async () => {
    render(<FxChartScreen role="member" />);
    await screen.findByTestId("workspace");
    fireEvent.change(screen.getByLabelText("Connection"), { target: { value: "c2" } });
    await waitFor(() => expect(screen.getByTestId("workspace").dataset.connection).toBe("c2"));
  });

  it("tools: sizes a position from the broker symbol's own settings", async () => {
    render(<FxToolsScreen />);
    fireEvent.click(await screen.findByRole("button", { name: "Pick gold" }));
    await screen.findByRole("region", { name: "Broker position size" });
    fireEvent.change(screen.getByLabelText("Stop distance (points of 0.01)"), { target: { value: "500" } });
    const result = await screen.findByRole("region", { name: "Broker size result" });
    expect(result.textContent).toContain("0.20 lots");
    expect(result.textContent).toContain("100.00 USD");
    const costs = screen.getByRole("region", { name: "Broker costs" });
    expect(costs.textContent).toContain("26 points · 26.00 USD per lot");
    expect(costs.textContent).toContain("long -71.04, short -84.12");
  });

  it("backtest: no longer says broker symbols are unsupported, and lists them before the labelled sample pairs", async () => {
    vi.mocked(strategies.listStrategies).mockResolvedValue([{ id: "s1", name: "Trend", description: "", created_at: "" }]);
    vi.mocked(strategies.listVersions).mockResolvedValue([{ id: "v1", strategy_id: "s1", version_int: 1, dsl_json: { context: { timeframe: "60m" } } } as unknown as StrategyVersion]);
    vi.mocked(fx.listFxPairs).mockResolvedValue({ badge: "GLOBAL-SIM", data_sources: [], items: [{ instrument_id: "sample-eur", symbol: "EURUSD", name: "Euro / US Dollar" } as FxPair] });
    vi.mocked(mt5.listMt5Series).mockResolvedValue({ items: [{ instrument_id: "series-gold", symbol: "XAUUSD.m", description: "Gold", refusal: null, timeframes: [{ timeframe: "H1", bars: 96, from: "", to: "" }] }] });
    render(<FxBacktestScreen />);
    const symbol = (await screen.findByLabelText("Symbol")) as HTMLSelectElement;
    expect(screen.queryByText(/Backtests on broker symbols are not available yet/)).toBeNull();
    expect(Array.from(symbol.options).map((o) => o.text)).toEqual([
      "Broker symbols with stored bars", "XAUUSD.m · H1", "Offline sample (synthetic prices)", "EURUSD · Euro / US Dollar · offline sample",
    ]);
    await waitFor(() => expect(symbol.value).toBe("series-gold"));
  });
});
