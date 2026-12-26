// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as auth from "../../api/auth";
import * as mt5 from "../../api/mt5";
import * as rates from "../../api/rates";
import * as system from "../../api/system";
import { AppShell } from "./AppShell";

vi.mock("../../api/auth", () => ({ getMe: vi.fn() }));
vi.mock("../../api/connections", () => ({ getLiveStatus: vi.fn(() => Promise.reject(new Error("offline"))) }));
vi.mock("../../api/market", () => ({ getMarketStatus: vi.fn(() => Promise.reject(new Error("offline"))) }));
vi.mock("../../api/rates", () => ({ getRates: vi.fn(() => Promise.resolve(null)), getRatesFull: vi.fn() }));
vi.mock("../../api/fx", () => ({ getFxMarket: vi.fn(() => new Promise(() => undefined)) }));
vi.mock("../../api/system", () => ({ getGlobalKillSwitch: vi.fn(), setGlobalKillSwitch: vi.fn() }));
vi.mock("../../api/mt5", async (original) => ({ ...(await original<typeof import("../../api/mt5")>()), listMt5Connections: vi.fn(), listMt5Approvals: vi.fn(), putMt5Risk: vi.fn(), approveMt5Order: vi.fn(), rejectMt5Order: vi.fn() }));
vi.mock("../Watchlist", () => ({ Watchlist: () => <div>screen:Watchlist</div> }));
vi.mock("../JournalScreen", () => ({ JournalScreen: () => <div>screen:JournalScreen</div> }));
vi.mock("../BacktestsScreen", () => ({ BacktestsScreen: ({ target }: { target: { strategyId: string } | null }) => <div>screen:BacktestsScreen<i>picked:{target?.strategyId ?? "none"}</i></div> }));
vi.mock("../SignalsPage", () => ({ SignalsPage: () => <div>screen:SignalsPage</div> }));
vi.mock("../StrategyStudio", () => ({ StrategyStudio: ({ onOpenBacktests }: { onOpenBacktests: (pick: { strategyId: string; versionId: string }) => void }) => (
  <div>screen:StrategyStudio<button type="button" onClick={() => onOpenBacktests({ strategyId: "euro", versionId: "v1" })}>backtest it</button></div>)  }));
vi.mock("../TradingScreen", () => ({ TradingScreen: () => <div>screen:TradingScreen</div> }));
vi.mock("../OptionChain", () => ({ OptionChain: () => <div>screen:OptionChain</div> }));
vi.mock("../HomeScreen", () => ({ HomeScreen: ({ market }: { market: string }) => <div>screen:Home {market}</div> }));
vi.mock("../orderflow/OrderFlowPanel", () => ({ OrderFlowPanel: () => <div>screen:OrderFlow</div> }));
vi.mock("../india-orderflow/IndiaFlowPanel", () => ({ IndiaFlowPanel: () => <div>screen:IndiaFlow</div> }));
vi.mock("../PaperPanel", () => ({ PaperPanel: () => <div>screen:PaperPanel</div> }));
vi.mock("../DailySummary", () => ({ DailySummary: () => <div>screen:DailySummary</div> }));
vi.mock("../fx/FxBacktestScreen", () => ({ FxBacktestScreen: ({ target }: { target: { strategyId: string } | null }) => <div>screen:FxBacktestScreen<i>picked:{target?.strategyId ?? "none"}</i></div> }));
vi.mock("../fx/FxChartScreen", () => ({ FxChartScreen: ({ initial }: { initial: { connection: string; symbol: string } | null }) => <div>screen:FxChartScreen {initial === null ? "none" : `${initial.connection}/${initial.symbol}`}</div> }));
vi.mock("../fx/FxToolsScreen", () => ({ FxToolsScreen: () => <div>screen:FxToolsScreen</div> }));
vi.mock("../mt5/Mt5ActivityScreen", () => ({ Mt5ActivityScreen: ({ tab }: { tab: string }) => <div>screen:Mt5Activity {tab}</div> }));
vi.mock("../mt5/Mt5BotsScreen", () => ({ Mt5BotsScreen: ({ report }: { report?: boolean }) => <div>screen:Mt5Bots {report ? "report" : "list"}</div> }));
vi.mock("../mt5/Mt5MarketsScreen", () => ({ Mt5MarketsScreen: () => <div>screen:Mt5Markets</div> }));
vi.mock("../UnderlyingsScreen", () => ({ UnderlyingsScreen: () => <div>screen:Underlyings</div> }));
vi.mock("../ChargesCalculator", () => ({ ChargesCalculator: () => <div>screen:ChargesCalculator</div> }));
vi.mock("./SettingsScreen", () => ({
  SettingsScreen: ({ place, onOpen, onRatesChanged }: { place: { tab: string; sub: string }; onOpen: (view: string) => void; onRatesChanged: () => void }) => (
    <div>screen:Settings {place.tab}/{place.sub}
      <button type="button" onClick={() => onOpen("mt5")}>open old mt5</button>
      <button type="button" onClick={onRatesChanged}>rates changed</button>
    </div>
  ),
}));
const user = (role: string, id = "u1") => ({ id, email: `${role}@local`, role }) as unknown as auth.AuthUser;
const connection = (over: Record<string, unknown> = {}) =>
  ({ id: "c1", label: "Demo EUR", state: "online", is_demo: true, kill_switch: false, account: null, ...over }) as unknown as mt5.Mt5Connection;

beforeEach(() => {
  window.localStorage.clear();
  window.location.hash = "";
  vi.mocked(auth.getMe).mockResolvedValue(user("owner"));
  vi.mocked(system.getGlobalKillSwitch).mockResolvedValue({ enabled: false } as never);
  vi.mocked(mt5.listMt5Connections).mockResolvedValue({ items: [connection()] } as never);
  vi.mocked(mt5.listMt5Approvals).mockResolvedValue({ items: [] });
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  vi.restoreAllMocks();
});

async function mount() {
  render(<AppShell onSignOut={vi.fn()} />);
  await screen.findByRole("button", { name: /owner@local|viewer@local|trader@local/ });
}
const pill = (name: string) => screen.getByRole("button", { name });

describe("Shell menu", () => {
  it("shows the same ten pills in order for India and for Forex, Home first", async () => {
    await mount();
    const names = () => within(screen.getByRole("navigation", { name: "Main" })).getAllByRole("button").map((b) => b.textContent);
    const india = names();
    expect(india).toEqual(["Home", "Markets", "Chart", "OrderFlow", "Strategies", "Backtests", "Automation", "Activity", "Tools", "Settings"]);
    fireEvent.click(screen.getByRole("button", { name: "Forex" }));
    expect(names()).toEqual(india);
  });

  it("opens the screens of each market behind the same pills", async () => {
    await mount();
    expect(await screen.findByText("screen:Home india")).toBeTruthy(); // each market opens on Home
    fireEvent.click(pill("Markets"));
    expect(screen.getByText("screen:OptionChain")).toBeTruthy();
    fireEvent.click(pill("Chart"));
    expect(screen.getByText("screen:TradingScreen")).toBeTruthy();
    fireEvent.click(pill("OrderFlow"));
    expect(screen.getByText("screen:IndiaFlow")).toBeTruthy(); // India never shows the gold feed
    fireEvent.click(pill("Automation"));
    expect(screen.getByText("screen:PaperPanel")).toBeTruthy();
    fireEvent.click(screen.getByRole("tab", { name: "Signals" }));
    expect(screen.getByText("screen:SignalsPage")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Forex" }));
    expect(screen.getByText("screen:Mt5Bots list")).toBeTruthy();
    fireEvent.click(pill("Home"));
    expect(screen.getByText("screen:Home forex")).toBeTruthy();
    fireEvent.click(pill("Backtests"));
    fireEvent.click(screen.getByRole("tab", { name: /Trendline|TLB/ }));
    expect(screen.getByText("screen:Mt5Bots report")).toBeTruthy();
    fireEvent.click(pill("Activity"));
    expect(screen.getByText(/screen:Mt5Activity orders/)).toBeTruthy();
    fireEvent.click(pill("Tools"));
    expect(screen.getByText("screen:FxToolsScreen")).toBeTruthy();
    fireEvent.click(pill("Strategies"));
    expect(screen.getByText("screen:StrategyStudio")).toBeTruthy();
  });

  it("opens a backtest on the strategy picked there, and never carries a Forex pick over to India", async () => {
    await mount();
    fireEvent.click(screen.getByRole("button", { name: "Forex" }));
    fireEvent.click(pill("Strategies"));
    fireEvent.click(screen.getByRole("button", { name: "backtest it" }));
    expect(screen.getByText("screen:FxBacktestScreen")).toBeTruthy();
    expect(screen.getByText(/^picked:/).textContent).toBe("picked:euro");
    fireEvent.click(screen.getByRole("button", { name: "India" }));
    fireEvent.click(pill("Backtests"));
    expect(screen.getByText("screen:BacktestsScreen")).toBeTruthy();
    expect(screen.getByText(/^picked:/).textContent).toBe("picked:none");
  });

  it("remembers the market per signed-in user, and not across users", async () => {
    await mount();
    fireEvent.click(screen.getByRole("button", { name: "Forex" }));
    expect(window.localStorage.getItem("algo.market.v1.u1")).toBe("forex");
    cleanup();
    window.location.hash = "";
    await mount();
    await waitFor(() => expect(screen.getByRole("button", { name: "Forex" }).getAttribute("aria-pressed")).toBe("true"));
    cleanup();
    window.location.hash = "";
    vi.mocked(auth.getMe).mockResolvedValue(user("owner", "u2"));
    await mount();
    expect(screen.getByRole("button", { name: "India" }).getAttribute("aria-pressed")).toBe("true");
  });

  it("opens an old MT5 chart link inside the shell with its context, on the Forex market", async () => {
    window.location.hash = "#/mt5/chart?c=c1&s=EURUSD.m&tf=H1";
    await mount();
    expect(await screen.findByText(/screen:FxChartScreen c1\/EURUSD.m/)).toBeTruthy();
    expect(screen.getByRole("button", { name: "Forex" }).getAttribute("aria-pressed")).toBe("true");
    expect(pill("Chart").getAttribute("aria-current")).toBe("page");
  });

  it("switches the market when an address of the other market opens", async () => {
    await mount();
    act(() => { window.location.hash = "#/forex/backtests/fx"; });
    expect(await screen.findByText("screen:FxBacktestScreen")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Forex" }).getAttribute("aria-pressed")).toBe("true");
  });

  it("keeps the Users section of Settings for the owner only", async () => {
    window.location.hash = "#/settings/users";
    vi.mocked(auth.getMe).mockResolvedValue(user("viewer"));
    await mount();
    expect(await screen.findByText(/screen:Settings (connections|risk)/)).toBeTruthy();
    expect(screen.queryByText("screen:Settings users/")).toBeNull();
  });
});

describe("Shell places and failures", () => {
  it("keeps an owner-only Users address for the owner before and after the user loads", async () => {
    window.location.hash = "#/settings/users";
    await mount();
    expect(await screen.findByText("screen:Settings users/")).toBeTruthy();
    // The old address without a market is rewritten to the market's own Settings address.
    expect(window.location.hash).toBe("#/india/settings/users");
  });

  it("sends a viewer from the Users address to Connections and corrects the address", async () => {
    window.location.hash = "#/settings/users";
    vi.mocked(auth.getMe).mockResolvedValue(user("viewer"));
    await mount();
    expect(await screen.findByText("screen:Settings connections/flattrade")).toBeTruthy();
    expect(window.location.hash).toBe("#/india/settings/connections/flattrade");
  });

  it("restores the remembered market on a shared Settings address", async () => {
    window.localStorage.setItem("algo.market.v1.u1", "forex");
    window.location.hash = "#/settings/risk";
    await mount();
    await waitFor(() => expect(screen.getByRole("button", { name: "Forex" }).getAttribute("aria-pressed")).toBe("true"));
    expect(screen.getByText("screen:Settings risk/")).toBeTruthy();
  });

  it("switches to Forex and remembers it when the old MT5 view opens from India Settings", async () => {
    await mount();
    fireEvent.click(pill("Settings"));
    fireEvent.click(await screen.findByRole("button", { name: "open old mt5" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Forex" }).getAttribute("aria-pressed")).toBe("true"));
    expect(screen.getByText("screen:Settings connections/mt5")).toBeTruthy();
    expect(window.localStorage.getItem("algo.market.v1.u1")).toBe("forex");
  });

  it("switches the market while Settings is open, keeping the section", async () => {
    window.location.hash = "#/settings/risk";
    await mount();
    fireEvent.click(screen.getByRole("button", { name: "Forex" }));
    expect(screen.getByRole("button", { name: "Forex" }).getAttribute("aria-pressed")).toBe("true");
    expect(screen.getByText("screen:Settings risk/")).toBeTruthy();
    expect(window.localStorage.getItem("algo.market.v1.u1")).toBe("forex");
    fireEvent.click(screen.getByRole("button", { name: "India" }));
    expect(window.localStorage.getItem("algo.market.v1.u1")).toBe("india");
  });

  it("moves from India's Flattrade settings to Forex's MT5 settings when the market switches", async () => {
    window.location.hash = "#/india/settings/connections/flattrade";
    await mount();
    expect(await screen.findByText("screen:Settings connections/flattrade")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Forex" }));
    expect(await screen.findByText("screen:Settings connections/mt5")).toBeTruthy();
    expect(window.location.hash).toBe("#/forex/settings/connections/mt5");
    fireEvent.click(screen.getByRole("button", { name: "India" }));
    expect(await screen.findByText("screen:Settings connections/flattrade")).toBeTruthy();
  });

  it("opens the underlyings and the charges calculator in India", async () => {
    await mount();
    fireEvent.click(pill("Markets"));
    fireEvent.click(screen.getByRole("tab", { name: "Underlyings" }));
    expect(screen.getByText("screen:Underlyings")).toBeTruthy();
    fireEvent.click(pill("Tools"));
    expect(screen.getByText("screen:ChargesCalculator")).toBeTruthy();
  });

  it("shows why the user or the rates could not be read, and when the rates refresh fails", async () => {
    vi.mocked(auth.getMe).mockRejectedValue(new Error("session lookup failed"));
    vi.mocked(rates.getRates).mockRejectedValueOnce(new Error("rates down"));
    render(<AppShell onSignOut={vi.fn()} />);
    const alert = await screen.findByRole("alert");
    await waitFor(() => expect(alert.textContent).toMatch(/Could not read/));
    expect(document.body.textContent).toMatch(/session lookup failed/);
    expect(document.body.textContent).toMatch(/rates down/);
  });

  it("shows each market only its own messages, and drops one once the read works again", async () => {
    vi.mocked(system.getGlobalKillSwitch).mockRejectedValue(new Error("kill read failed"));
    vi.mocked(mt5.listMt5Connections).mockRejectedValueOnce(new Error("bridge list failed"));
    await mount();
    await waitFor(() => expect(screen.getByRole("alert").textContent).toMatch(/kill read failed/));
    expect(document.body.textContent).not.toMatch(/MT5 connections/);
    expect(screen.queryByRole("button", { name: /^Approvals/ })).toBeNull(); // the MT5 approvals bell is Forex's
    fireEvent.click(screen.getByRole("button", { name: "Forex" }));
    await waitFor(() => expect(document.body.textContent).toMatch(/Could not read the MT5 connections: bridge list failed/));
    expect(document.body.textContent).not.toMatch(/kill read failed/); // India's kill switch is not Forex's
    expect(screen.getByRole("button", { name: /^Approvals/ })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "India" }));
    expect(document.body.textContent).not.toMatch(/MT5 connections/);
  });

  it("shows the failure when the rates refresh after a change fails", async () => {
    await mount();
    fireEvent.click(pill("Settings"));
    vi.mocked(rates.getRates).mockRejectedValueOnce(new Error("refresh failed"));
    fireEvent.click(await screen.findByRole("button", { name: "rates changed" }));
    expect((await screen.findByText(/refresh failed/)).getAttribute("role")).toBe("alert");
  });
});

describe("Header", () => {
  it("shows the India chips, one kill switch that asks first, and the IST clock with UTC on hover", async () => {
    vi.mocked(system.setGlobalKillSwitch).mockResolvedValue({ enabled: true } as never);
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(true);
    await mount();
    expect(screen.getByText(/PAPER/)).toBeTruthy();
    expect(screen.getAllByRole("button", { name: /Kill switch/ })).toHaveLength(1);
    expect(screen.getByLabelText("IST clock").getAttribute("title")).toMatch(/UTC$/);
    fireEvent.click(await screen.findByRole("button", { name: "Kill switch · paper" }));
    await waitFor(() => expect(system.setGlobalKillSwitch).toHaveBeenCalledWith(true));
    expect(confirm).toHaveBeenCalledTimes(1);
    expect((await screen.findAllByText(/Kill switch is on/)).length).toBe(1);
  });

  it("does not switch anything on when the confirmation is declined", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(false);
    await mount();
    fireEvent.click(await screen.findByRole("button", { name: "Kill switch · paper" }));
    expect(system.setGlobalKillSwitch).not.toHaveBeenCalled();
  });

  it("shows the Forex chips and the MT5 kill switch through the existing risk call, and no India switch", async () => {
    vi.mocked(mt5.putMt5Risk).mockResolvedValue({} as never);
    await mount();
    fireEvent.click(screen.getByRole("button", { name: "Forex" }));
    expect(await screen.findByText(/Demo EUR · online/)).toBeTruthy();
    expect(screen.getByText("DEMO")).toBeTruthy();
    const kill = await screen.findAllByRole("button", { name: "Kill switch · MT5" });
    expect(kill).toHaveLength(1);
    fireEvent.click(kill[0]);
    await waitFor(() => expect(mt5.putMt5Risk).toHaveBeenCalledWith("c1", { kill_switch: true }));
    expect(system.setGlobalKillSwitch).not.toHaveBeenCalled();
  });

  it("asks before the MT5 kill switch is turned off", async () => {
    vi.mocked(mt5.listMt5Connections).mockResolvedValue({ items: [connection({ kill_switch: true })] } as never);
    vi.mocked(mt5.putMt5Risk).mockResolvedValue({} as never);
    await mount();
    fireEvent.click(screen.getByRole("button", { name: "Forex" }));
    fireEvent.click(await screen.findByRole("button", { name: "KILL SWITCH ON · MT5" }));
    expect(mt5.putMt5Risk).not.toHaveBeenCalled();
    fireEvent.click(await screen.findByRole("button", { name: "Turn off" }));
    await waitFor(() => expect(mt5.putMt5Risk).toHaveBeenCalledWith("c1", { kill_switch: false }));
  });

  it("labels the account SAMPLE when there is no MT5 connection", async () => {
    vi.mocked(mt5.listMt5Connections).mockResolvedValue({ items: [] } as never);
    await mount();
    fireEvent.click(screen.getByRole("button", { name: "Forex" }));
    expect(await screen.findByText("SAMPLE")).toBeTruthy();
    expect(screen.getByText("No MT5 connection")).toBeTruthy();
  });

  it("shows one full-width banner, the kill switch over an offline bridge", async () => {
    vi.mocked(mt5.listMt5Connections).mockResolvedValue({ items: [connection({ state: "offline", kill_switch: true })] } as never);
    await mount();
    fireEvent.click(screen.getByRole("button", { name: "Forex" }));
    await screen.findByText(/Kill switch is on: the app refuses/);
    expect(document.querySelectorAll(".banner:not(.notice)")).toHaveLength(1);
  });
});