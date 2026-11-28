import { describe, expect, it } from "vitest";
import type { Mt5Account } from "../api/mt5";
import { HOW_TO_STEPS, BRIDGE_FILE, accountRows, demoText, lastSeenText, priceText, quoteText, stateLabel, stateVariant } from "./mt5";

describe("price text", () => {
  it("shows exactly the quote's digits, padding or rounding on the digits with no float", () => {
    expect(priceText("1.08012", 5)).toBe("1.08012");
    expect(priceText("1.08", 5)).toBe("1.08000");
    expect(priceText("1.080126", 5)).toBe("1.08013");
    expect(priceText("1.080124", 5)).toBe("1.08012");
    expect(priceText("150", 3)).toBe("150.000");
    expect(priceText("0.999999", 2)).toBe("1.00");
    expect(priceText("2.5", 0)).toBe("3");
    expect(priceText("2.4", 0)).toBe("2");
    expect(priceText("0.00001", 5)).toBe("0.00001");
  });

  it("leaves a value it cannot read as it came", () => {
    expect(priceText("abc", 5)).toBe("abc");
    expect(priceText("1.2", 9)).toBe("1.2");
  });

  it("builds the quote row with the symbol as plain text", () => {
    expect(quoteText({ symbol: "EURUSD", bid: "1.08012", ask: "1.08020", time_msc: 1, digits: 5 })).toEqual({ symbol: "EURUSD", bid: "1.08012", ask: "1.08020" });
    expect(quoteText({ symbol: "<b>X</b>", bid: "1.1", ask: "1.2", time_msc: 1, digits: 3 }).symbol).toBe("<b>X</b>");
  });
});

describe("connection text", () => {
  const account: Mt5Account = { login: "12345678", server: "Vantage-Demo", currency: "USD", trade_mode: "demo", leverage: 500, balance: "10000.5", equity: "10012.25" };

  it("lists the account rows with leverage as a ratio and money with its currency", () => {
    const rows = Object.fromEntries(accountRows(account).map((r) => [r.label, r.value]));
    expect(rows).toEqual({ Login: "12345678", Server: "Vantage-Demo", Currency: "USD", Leverage: "1:500", Balance: "10,000.50 USD", Equity: "10,012.25 USD" });
  });

  it("words the three states and the demo status", () => {
    expect(["never_seen", "online", "offline"].map((s) => stateLabel(s as "online"))).toEqual(["Never seen", "Online", "Offline"]);
    expect(stateVariant("online")).toBe("reviewed");
    expect(stateVariant("offline")).toBe("review");
    expect(stateVariant("never_seen")).toBe("status");
    expect(demoText({ is_demo: true }).text).toBe("Demo account");
    expect(demoText({ is_demo: false }).text).toBe("NOT A DEMO ACCOUNT");
    expect(demoText({ is_demo: null }).text).toBe("Demo status unknown");
  });

  it("shows last seen in IST, or Not yet", () => {
    expect(lastSeenText(null)).toBe("Not yet");
    expect(lastSeenText("2026-11-28T04:00:00+00:00")).toContain("9:30");
    expect(lastSeenText("2026-11-28T04:00:00+00:00")).toContain("IST");
  });

  it("has the six owner steps and names the bridge file", () => {
    expect(HOW_TO_STEPS).toHaveLength(6);
    expect(BRIDGE_FILE).toBe("mt5/AlgoBridge.mq5");
    expect(HOW_TO_STEPS[2]).toContain("mt5/AlgoBridge.mq5");
  });
});
