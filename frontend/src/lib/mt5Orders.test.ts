import { describe, expect, it } from "vitest";
import type { Mt5Connection, Mt5Symbol } from "../api/mt5";
import { RISK, orderRecord } from "../components/mt5/mt5TestData";
import {
  EMPTY_TICKET, actionText, canManage, closeProblem, entryPrice, lotsFit, marginNeeded, messageText, moneyBetween, pointsBetween,
  stopPrice, ticketNumbers, ticketProblems, ticketRequest, valuePerPoint, type TicketInput,
} from "./mt5Orders";

const eur: Mt5Symbol = {
  name: "EURUSD.m", base_name: "EURUSD", group: "Forex M", path: "Forex M\\EURUSD.m", description: "Euro vs US Dollar", digits: 5, point: "0.00001", contract_size: "100000",
  tick_size: "0.00001", tick_value: "1", volume_min: "0.01", volume_max: "100", volume_step: "0.01", currency_base: "EUR", currency_profit: "USD", currency_margin: "EUR",
  trade_mode: 4, calc_mode: 0, swap_mode: 1, swap_long: "-6.5", swap_short: "1.2", stops_level: 0, sessions: { mon: [], tue: [], wed: [], thu: [], fri: [], sat: [], sun: [] },
  active: true, updated_at: "2026-12-02T10:00:00+00:00",
};
const gold: Mt5Symbol = { ...eur, name: "XAUUSD.m", digits: 2, point: "0.01", tick_size: "0.01", contract_size: "100", currency_base: "XAU", currency_margin: "XAU", stops_level: 0 };
const connection = (over: Partial<Mt5Connection> = {}): Mt5Connection => ({
  id: "c1", label: "demo", state: "online", last_seen_at: "", bridge_version: "0.3.0", is_demo: true,
  account: { login: "1", server: "S", currency: "USD", trade_mode: "demo", leverage: 500, balance: "10000.00", equity: "10000.00" },
  terminal: { build: 1, connected: true, trade_allowed: true, company: "x" }, quote: null, orders_allowed: true, orders_note: "ok", created_at: "",
  orders_enabled: true, kill_switch: false, bridge_trading: { allowed: true, max_lots_per_order: "0.1000", max_open_positions: 5, done: 0, refused: 0, last: "" }, ...over,
});
const ctx = (over: Partial<Parameters<typeof ticketProblems>[1]> = {}) => ({ symbol: eur, bid: "1.08012", ask: "1.08020", risk: RISK, connection: connection(), ...over });
const buy = (over: Partial<TicketInput> = {}): TicketInput => ({ ...EMPTY_TICKET, lots: "0.01", sl: "1.07900", tp: "1.08300", ...over });

describe("ticket maths is exact decimal arithmetic", () => {
  it("values a point and the money at the stop and the target without float error", () => {
    expect(valuePerPoint(eur, "0.01")).toBe("0.01");
    expect(valuePerPoint(gold, "0.1")).toBe("0.1");
    // 0.07 lots, 123 points: a float would give 8.610000000000001; exact is 8.61
    expect(moneyBetween(eur, "0.07", "1.08020", "1.06790")).toBe("86.10");
    expect(moneyBetween(eur, "0.03", "1.08020", "1.07900")).toBe("3.60");
    expect(moneyBetween(gold, "0.01", "3665.76", "3600.00")).toBe("65.76");
    expect(moneyBetween({ tick_size: "0", tick_value: "1" }, "0.01", "1", "2")).toBeNull();
  });

  it("turns a distance in points into a price at the symbol's digits, on the loss or the profit side", () => {
    expect(stopPrice("points", "100", "sl", "buy", "1.08020", eur)).toBe("1.07920");
    expect(stopPrice("points", "100", "tp", "buy", "1.08020", eur)).toBe("1.08120");
    expect(stopPrice("points", "100", "sl", "sell", "1.08012", eur)).toBe("1.08112");
    expect(stopPrice("points", "100", "tp", "sell", "1.08012", eur)).toBe("1.07912");
    expect(stopPrice("points", "25", "sl", "buy", "3665.76", gold)).toBe("3665.51");
    expect(stopPrice("price", "1.0790", "sl", "buy", "1.0802", eur)).toBe("1.0790");
    expect(stopPrice("points", "", "sl", "buy", "1.08", eur)).toBeNull();
    expect(stopPrice("points", "abc", "sl", "buy", "1.08", eur)).toBeNull();
    expect(pointsBetween("1.08020", "1.07900", eur)).toBe("120");
    expect(pointsBetween("3665.76", "3665.51", gold)).toBe("25");
  });

  it("enters at the ask for a buy and the bid for a sell, or at the typed price", () => {
    expect(entryPrice(buy(), "1.08012", "1.08020")).toBe("1.08020");
    expect(entryPrice(buy({ side: "sell" }), "1.08012", "1.08020")).toBe("1.08012");
    expect(entryPrice(buy({ kind: "limit", price: "1.0750" }), "1.08012", "1.08020")).toBe("1.0750");
    expect(entryPrice(buy({ kind: "limit", price: "" }), "1.08012", "1.08020")).toBeNull();
  });

  it("estimates margin only where it is exact enough, and says so otherwise", () => {
    const m = marginNeeded(eur, "0.01", "1.08020", connection());
    expect(m.amount).toBe("2.16"); // 0.01 x 100000 x 1.0802 / 500
    expect(m.note).toContain("Estimated");
    const yen = marginNeeded({ ...eur, name: "USDJPY.m", currency_profit: "JPY" }, "0.01", "150.1", connection());
    expect(yen.amount).toBeNull();
    expect(yen.note).toContain("JPY");
    expect(marginNeeded(eur, "", "1.08", connection()).amount).toBeNull();
  });

  it("collects what the confirm step shows", () => {
    const n = ticketNumbers(buy(), ctx());
    expect(n).toMatchObject({ entry: "1.08020", slPrice: "1.07900", tpPrice: "1.08300", valuePerPoint: "0.01", lossAtStop: "1.20", profitAtTarget: "2.80" });
    expect(n.margin.amount).toBe("2.16");
  });
});

describe("lots and the client-side checks", () => {
  it("fits lots to the minimum, maximum and step exactly", () => {
    expect(lotsFit(eur, "0.01")).toBe(true);
    expect(lotsFit(eur, "0.07")).toBe(true);
    expect(lotsFit(eur, "0.015")).toBe(false);
    expect(lotsFit(eur, "0.005")).toBe(false);
    expect(lotsFit(eur, "100.01")).toBe(false);
    expect(lotsFit(eur, "0")).toBe(false);
    expect(lotsFit(eur, "abc")).toBe(false);
    expect(lotsFit({ ...eur, volume_min: "0.10", volume_step: "0.05" }, "0.15")).toBe(true);
    expect(lotsFit({ ...eur, volume_min: "0.10", volume_step: "0.05" }, "0.12")).toBe(false);
  });

  it("is clear when a ticket can be sent", () => {
    expect(ticketProblems(buy(), ctx())).toEqual([]);
  });

  it("puts the connection's own reason first when orders are not allowed", () => {
    const c = connection({ orders_allowed: false, orders_note: "Orders are switched off on the server (MT5_ORDERS_ENABLED is not true)." });
    expect(ticketProblems(buy(), ctx({ connection: c }))[0]).toContain("MT5_ORDERS_ENABLED");
    const off = connection({ bridge_trading: { allowed: false, max_lots_per_order: "0.1", max_open_positions: 5, done: 0, refused: 0, last: "" } });
    expect(ticketProblems(buy(), ctx({ connection: off }))[0]).toContain("InpAllowTrading");
  });

  it("refuses lots over the risk limit and over the bridge's own limit", () => {
    expect(ticketProblems(buy({ lots: "0.11" }), ctx())[0]).toContain("Over your limit of 0.1 lots");
    const loose = { ...RISK, max_lots_per_order: "0.5" };
    expect(ticketProblems(buy({ lots: "0.20" }), ctx({ risk: loose }))[0]).toContain("bridge's own limit of 0.1 lots");
    expect(ticketProblems(buy({ lots: "" }), ctx())[0]).toBe("Enter the lots.");
    expect(ticketProblems(buy({ lots: "0.015" }), ctx())[0]).toContain("steps of 0.01");
  });

  it("needs a price, a stop loss when required, and stops on the right side", () => {
    expect(ticketProblems(buy({ sl: "" }), ctx())).toContain("A stop loss is required (risk settings).");
    expect(ticketProblems(buy({ sl: "" }), ctx({ risk: { ...RISK, require_stop: false } }))).toEqual([]);
    expect(ticketProblems(buy({ sl: "1.0850" }), ctx())[0]).toContain("The stop loss must be below 1.08012");
    expect(ticketProblems(buy({ tp: "1.0700" }), ctx())[0]).toContain("The take profit must be above 1.08012");
    expect(ticketProblems(buy({ side: "sell", sl: "1.0700", tp: "1.0900" }), ctx())).toHaveLength(2);
    expect(ticketProblems(buy({ sl: "abc" }), ctx()).join(" ")).toContain("not a number");
    expect(ticketProblems(buy({ sl: "1.0790123" }), ctx()).join(" ")).toContain("5 decimals");
    expect(ticketProblems(buy(), ctx({ bid: null, ask: null }))[0]).toContain("No live price");
  });

  it("keeps stops the broker's stops level away", () => {
    const far = { ...eur, stops_level: 50 };
    expect(ticketProblems(buy({ sl: "1.07990" }), ctx({ symbol: far }))[0]).toContain("at least 0.0005 away");
    expect(ticketProblems(buy({ sl: "1.07950" }), ctx({ symbol: far }))).toEqual([]);
  });

  it("puts limit and stop prices on the right side of the market", () => {
    const limit = (side: "buy" | "sell", price: string) => ticketProblems(buy({ kind: "limit", side, price, sl: side === "buy" ? "1.05" : "1.12", tp: side === "buy" ? "1.09" : "1.05" }), ctx());
    expect(limit("buy", "1.0750")).toEqual([]);
    expect(limit("buy", "1.0900")[0]).toContain("must be below the ask");
    expect(limit("sell", "1.0900")).toEqual([]);
    expect(limit("sell", "1.0700")[0]).toContain("must be above the bid");
    const stop = (side: "buy" | "sell", price: string) => ticketProblems(buy({ kind: "stop", side, price, sl: side === "buy" ? "1.05" : "1.12", tp: side === "buy" ? "1.12" : "1.04" }), ctx());
    expect(stop("buy", "1.0900")).toEqual([]);
    expect(stop("buy", "1.0700")[0]).toContain("must be above the ask");
    expect(stop("sell", "1.0700")).toEqual([]);
    expect(ticketProblems(buy({ kind: "limit", price: "" }), ctx())[0]).toBe("Enter the order price.");
  });

  it("builds a request of strings, with stops as prices and no price for a market order", () => {
    expect(ticketRequest(buy({ lots: "0.010" }), ctx())).toEqual({ action: "market", symbol: "EURUSD.m", side: "buy", volume: "0.01", sl: "1.07900", tp: "1.08300" });
    expect(ticketRequest(buy({ kind: "limit", price: "1.0750", slMode: "points", sl: "500", tp: "" }), ctx())).toEqual({
      action: "limit", symbol: "EURUSD.m", side: "buy", volume: "0.01", price: "1.0750", sl: "1.07000",
    });
    for (const value of Object.values(ticketRequest(buy(), ctx()))) expect(typeof value).toBe("string");
  });
});

describe("closing, and when the connection takes changes", () => {
  it("checks a part close: step, minimum, and what is left", () => {
    expect(closeProblem(eur, "0.02", "0.01")).toBe("");
    expect(closeProblem(eur, "0.02", "0.02")).toBe("");
    expect(closeProblem(eur, "0.02", "0.015")).toContain("steps of 0.01");
    expect(closeProblem(eur, "0.02", "0.03")).toContain("only 0.02 lots");
    expect(closeProblem(eur, "0.02", "")).toContain("Enter the lots");
    expect(closeProblem({ ...eur, volume_min: "0.10", volume_step: "0.10" }, "0.20", "0.20")).toBe("");
    expect(closeProblem({ ...eur, volume_min: "0.10", volume_step: "0.01" }, "0.15", "0.10")).toContain("below the smallest size");
  });

  it("allows changes when orders are allowed, and closing and cancelling under the kill switch", () => {
    expect(canManage(connection())).toBe(true);
    const killed = connection({ orders_allowed: false, kill_switch: true });
    expect(canManage(killed)).toBe(true);
    expect(canManage(connection({ orders_allowed: false, kill_switch: false }))).toBe(false);
    expect(canManage({ ...killed, orders_enabled: false })).toBe(false);
    expect(canManage({ ...killed, is_demo: false })).toBe(false);
    expect(canManage({ ...killed, state: "offline" })).toBe(false);
  });

  it("describes an order and what happened to it in plain words", () => {
    expect(actionText(orderRecord())).toBe("BUY market");
    expect(actionText(orderRecord({ action: "close_position", side: "sell", position_ticket: 7 }))).toBe("Close position 7 (sell)");
    expect(actionText(orderRecord({ action: "cancel_order", side: null, order_ticket: 9 }))).toBe("Cancel pending order 9");
    const done = orderRecord({ status: "done", result: { retcode: 10009, message: "Request executed", order_ticket: 1, deal_ticket: 2, price: "1.08020", volume: "0.01", bridge_time_msc: 1 } });
    expect(messageText(done)).toBe("Request executed. Filled 0.01 at 1.08020");
    expect(messageText(orderRecord({ status: "rejected", reason: "kill_switch: the kill switch is on" }))).toBe("kill_switch: the kill switch is on");
    expect(messageText(orderRecord({ status: "rejected", result: { retcode: 10019, message: "No money", order_ticket: null, deal_ticket: null, price: null, volume: null, bridge_time_msc: null } }))).toBe("Broker: No money (10019)");
  });
});
