import { describe, expect, it } from "vitest";
import type { FlattradeStatus } from "../api/broker";
import {
  callbackNotice,
  canManuallyStep,
  feedLag,
  liveModeBadge,
  reconnectBanner,
} from "./live";

const healthy: FlattradeStatus = {
  session: { connected: true, issued_at: null, expires_at: null },
  feed: {
    state: "CONNECTED",
    last_message_at: "2026-11-26T04:00:00+00:00",
    stale: false,
    subscriptions: 2,
    last_error: "",
  },
  runner: { owns_lock: true, last_run_at: null, watching: 2, last_error: "", last_summary: {} },
  feed_limits: {
    stale_seconds: 10,
    quote_max_age_option_seconds: 60,
    quote_max_age_future_seconds: 15,
  },
};

describe("reconnectBanner", () => {
  it("shows nothing while the session and feed are healthy", () => {
    expect(reconnectBanner(healthy).show).toBe(false);
    expect(reconnectBanner(null).show).toBe(false);
  });

  it("asks for a reconnect when there is no session or the session expired", () => {
    const missing = { ...healthy, session: { ...healthy.session, connected: false } };
    expect(reconnectBanner(missing)).toEqual({
      show: true,
      text: "Reconnect Flattrade: no valid session. New entries are blocked.",
    });
    const expired = { ...healthy, feed: { ...healthy.feed, state: "TOKEN_EXPIRED" } };
    expect(reconnectBanner(expired).text).toContain("Reconnect Flattrade");
  });

  it("warns when the feed is stale", () => {
    const stale = { ...healthy, feed: { ...healthy.feed, stale: true } };
    expect(reconnectBanner(stale).text).toContain("Feed stale");
  });
});

describe("feedLag", () => {
  it("reports whole seconds since the last message and never a negative number", () => {
    const at = Date.parse("2026-11-26T04:00:00+00:00");
    expect(feedLag("2026-11-26T04:00:00+00:00", at + 7_400)).toBe("7 s ago");
    expect(feedLag("2026-11-26T04:00:05+00:00", at)).toBe("0 s ago");
    expect(feedLag(null, at)).toBe("no message yet");
  });
});

describe("live labels and gates", () => {
  it("badges only live deployments and blocks manual steps on them", () => {
    expect(liveModeBadge("paper-live")).toBe("LIVE PAPER");
    expect(liveModeBadge("paper")).toBeNull();
    expect(canManuallyStep("paper-live")).toBe(false);
    expect(canManuallyStep("paper")).toBe(true);
  });

  it("reads the login redirect result from the URL", () => {
    expect(callbackNotice("?flattrade=connected")).toBe("Flattrade connected for today.");
    expect(callbackNotice("?flattrade=error&message=Refused%20by%20IP")).toBe("Refused by IP");
    expect(callbackNotice("?flattrade=missing-code")).toContain("login code");
    expect(callbackNotice("")).toBeNull();
  });
});
