import { describe, expect, it } from "vitest";
import type { LiveStatus } from "../api/connections";
import type { RatesMeta } from "../api/rates";
import {
  errorsFor,
  feedPill,
  formatClock,
  killSwitchConfirm,
  ownerGate,
  restartNote,
  roleLabel,
  selectBanners,
} from "./shell";

function status(over: {
  state?: string;
  connected?: boolean;
  stale?: boolean;
  age?: number | null;
  restart?: boolean;
  broker?: string | null;
}): LiveStatus {
  return {
    broker_id: over.broker === undefined ? "flattrade" : over.broker,
    restart_needed: over.restart ?? false,
    session: { connected: over.connected ?? true, issued_at: null, expires_at: null },
    feed: {
      state: over.state ?? "CONNECTED",
      last_message_at: null,
      last_message_age_seconds: over.age === undefined ? 1 : over.age,
      stale: over.stale ?? false,
      subscriptions: 0,
      last_error: "",
    },
    runner: { owns_lock: false, last_run_at: null, watching: 0, last_error: "", last_summary: {} },
    feed_limits: {
      stale_seconds: 10,
      quote_max_age_option_seconds: 60,
      quote_max_age_future_seconds: 15,
    },
  };
}

const review: RatesMeta = {
  rates_as_of: "2026-04-01",
  status: "RATES_TO_REVIEW",
  caveat: "Built-in placeholder rates.",
  rate_set: null,
};

const none = { market: "india" as const, killSwitchOn: false, status: null, bridge: null, rates: null, ratesDismissed: false };

describe("selectBanners", () => {
  it("shows nothing when everything is healthy", () => {
    expect(selectBanners({ ...none, status: status({}) })).toEqual([]);
    expect(selectBanners(none)).toEqual([]);
  });

  it("shows at most one banner: kill switch, then connection, then rates", () => {
    const all = { ...none, killSwitchOn: true, status: status({ state: "TOKEN_EXPIRED", restart: true }), rates: review };
    expect(selectBanners(all).map((b) => b.id)).toEqual(["kill-switch"]);
    expect(selectBanners({ ...all, killSwitchOn: false }).map((b) => b.id)).toEqual(["connection"]);
    expect(selectBanners({ ...all, killSwitchOn: false, status: status({}) }).map((b) => b.id)).toEqual(["rates"]);
  });

  it("words the kill switch banner for the current market", () => {
    expect(selectBanners({ ...none, killSwitchOn: true })[0].text).toContain("paper account");
    expect(selectBanners({ ...none, market: "forex", killSwitchOn: true })[0].text).toContain("MT5 order");
  });

  it("calls an expired token a danger and points to Connections", () => {
    const [banner] = selectBanners({ ...none, status: status({ state: "TOKEN_EXPIRED" }) });
    expect(banner.text).toContain("Token expired");
    expect(banner.action).toEqual({ label: "Open Connections", view: "connections" });
  });

  it("calls a stale feed on a live session a feed halt, with the age", () => {
    const [banner] = selectBanners({ ...none, status: status({ stale: true, age: 14.4 }) });
    expect(banner.tone).toBe("warn");
    expect(banner.text).toBe("Feed halt: no message for 14 s. New entries are blocked.");
  });

  it("leaves not logged in to the header chip: no banner on every screen", () => {
    const idle = status({ connected: false, stale: true, state: "IDLE", age: null });
    expect(selectBanners({ ...none, status: idle })).toEqual([]);
    const expired = status({ connected: false, stale: true, state: "TOKEN_EXPIRED", age: null });
    expect(selectBanners({ ...none, status: expired })[0]).toMatchObject({ id: "connection", tone: "danger" });
  });

  it("does not use a banner for the restart note", () => {
    expect(selectBanners({ ...none, status: status({ restart: true }) })).toEqual([]);
    expect(restartNote(status({ restart: true }))).toBe("Restart the backend to switch broker.");
    expect(restartNote(status({}))).toBeNull();
  });

  it("shows the rates banner for India once per session and not for reviewed rates", () => {
    const [banner] = selectBanners({ ...none, rates: review });
    expect(banner).toMatchObject({ id: "rates", dismissible: true });
    expect(banner.text).toBe("Rates to review. Built-in placeholder rates.");
    expect(selectBanners({ ...none, rates: review, ratesDismissed: true })).toEqual([]);
    expect(selectBanners({ ...none, rates: { ...review, status: "REVIEWED" } })).toEqual([]);
    expect(selectBanners({ ...none, market: "forex", rates: review })).toEqual([]);
  });

  it("warns about an MT5 bridge gone offline; never seen and no connection are header chips", () => {
    const forex = { ...none, market: "forex" as const };
    expect(selectBanners({ ...forex, bridge: { state: "ok", label: "Demo" } })).toEqual([]);
    expect(selectBanners({ ...forex, bridge: { state: "offline", label: "Demo" } })[0]).toMatchObject({ id: "connection", tone: "danger" });
    expect(selectBanners({ ...forex, bridge: { state: "never_seen", label: "Demo" } })).toEqual([]);
    expect(selectBanners({ ...forex, bridge: { state: "none" } })).toEqual([]);
    expect(selectBanners({ ...forex, bridge: { state: "offline", label: "Demo" }, killSwitchOn: true })[0].id).toBe("kill-switch");
  });
});
describe("feedPill", () => {
  it("is grey while checking or when the status cannot be read", () => {
    expect(feedPill(null, false)).toEqual({ tone: "grey", text: "Checking feed..." });
    expect(feedPill(null, true)).toEqual({ tone: "grey", text: "Status unavailable" });
  });

  it("names the broker and the state", () => {
    expect(feedPill(status({ connected: false }), false)).toEqual({
      tone: "grey",
      text: "Flattrade · Not connected",
    });
    expect(feedPill(status({ age: 0.6 }), false)).toEqual({ tone: "green", text: "Flattrade · Live · 1 s" });
    expect(feedPill(status({ stale: true, age: 14 }), false)).toEqual({
      tone: "amber",
      text: "Flattrade · Stale · 14 s",
    });
    expect(feedPill(status({ state: "TOKEN_EXPIRED" }), false)).toEqual({
      tone: "red",
      text: "Flattrade · Token expired",
    });
  });

  it("drops the broker name when none is configured", () => {
    expect(feedPill(status({ broker: null, connected: false }), false).text).toBe("Not connected");
  });
});

describe("ownerGate", () => {
  it("enables server-wide writes for the owner only", () => {
    expect(ownerGate("owner")).toEqual({ disabled: false, hint: null });
    expect(ownerGate("member")).toEqual({ disabled: true, hint: "Owner only" });
    expect(ownerGate(null)).toEqual({ disabled: true, hint: "Checking your role..." });
  });

  it("labels roles for display", () => {
    expect(roleLabel("owner")).toBe("Owner");
    expect(roleLabel(null)).toBe("");
  });
});

describe("formatClock", () => {
  it("shows Indian time on a 24-hour clock", () => {
    expect(formatClock(new Date("2026-11-27T04:00:05Z"))).toBe("09:30:05");
    expect(formatClock(new Date("2026-11-27T18:29:59Z"))).toBe("23:59:59");
  });
});

describe("killSwitchConfirm", () => {
  it("says what will happen", () => {
    expect(killSwitchConfirm(true)).toContain("blocked on every paper account and OrderFlow paper run");
    expect(killSwitchConfirm(true)).toContain("MT5 has its own switch");
    expect(killSwitchConfirm(true, "forex")).toContain("cancels the resting orders it placed");
    expect(killSwitchConfirm(false)).toContain("allowed again");
  });
});

describe("errorsFor", () => {
  it("keeps each market's messages to that market and shows shared ones in both", () => {
    const errors = { account: "A.", kill: "K.", mt5: "M.", rates: "R." };
    expect(errorsFor(errors, "india")).toBe("A. K. R.");
    expect(errorsFor(errors, "forex")).toBe("A. M.");
    expect(errorsFor({}, "forex")).toBe("");
  });
});
