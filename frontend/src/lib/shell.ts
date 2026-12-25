import type { LiveStatus } from "../api/connections";
import type { RatesMeta } from "../api/rates";
import { restartBanner } from "./connections";
import type { MarketId, ViewId } from "./nav";

export type Tone = "danger" | "warn" | "info";

export interface Banner {
  id: "kill-switch" | "connection" | "rates";
  tone: Tone;
  text: string;
  action?: { label: string; view: ViewId };
  dismissible: boolean;
}

/** The MT5 bridge of the selected connection. `none` means no connection exists yet. */
export type BridgeState = { state: "none" } | { state: "ok" | "offline" | "never_seen"; label: string };

export interface BannerInput {
  market: MarketId;
  killSwitchOn: boolean;
  status: LiveStatus | null;
  bridge: BridgeState | null;
  rates: RatesMeta | null;
  ratesDismissed: boolean;
}

function connectionBanner(input: BannerInput): Banner | null {
  if (input.market === "forex") {
    const { bridge } = input;
    // No connection yet, or a bridge that never checked in, is an everyday state: the header chip says it and
    // links to Connections. Only a bridge that was working and went offline is a banner.
    if (bridge === null || bridge.state === "ok" || bridge.state === "none" || bridge.state === "never_seen") return null;
    const action = { label: "Open Connections", view: "mt5" as ViewId };
    return { id: "connection", tone: "danger", text: `The MT5 bridge for ${bridge.label} is offline. Prices are not live and new orders are refused.`, action, dismissible: false };
  }
  const { status } = input;
  if (status === null) return null;
  const action = { label: "Open Connections", view: "connections" as ViewId };
  if (status.feed.state === "TOKEN_EXPIRED") {
    return { id: "connection", tone: "danger", text: "Token expired: log in to the broker again. New entries are blocked.", action, dismissible: false };
  }
  // Not logged in yet is an everyday state: the header chip ("Not logged in today") says it and links to
  // Connections, and the screens that need live prices say so in place. No banner on every screen.
  if (!status.session.connected) return null;
  if (status.feed.stale) {
    const age = status.feed.last_message_age_seconds;
    const since = age === null ? "within the limit" : `for ${Math.round(age)} s`;
    return { id: "connection", tone: "warn", text: `Feed halt: no message ${since}. New entries are blocked.`, action, dismissible: false };
  }
  return null;
}

/**
 * The one full-width banner of the shell, highest priority first: the current market's kill switch is on,
 * then a token that expired, a feed halt or a bridge gone offline, then rates to review. Not logged in yet and a
 * bridge that never checked in are header chips, not banners. Everything else is a chip or sits in its own panel.
 */
export function selectBanners(input: BannerInput): Banner[] {
  if (input.killSwitchOn) {
    return [{
      id: "kill-switch",
      tone: "danger",
      text: input.market === "forex"
        ? "Kill switch is on: the app refuses every new MT5 order and cancels the resting orders it placed. Closing, cancelling and changing stops still work."
        : "Kill switch is on: no new entries on any paper account or OrderFlow paper run. Exits still run.",
      dismissible: false,
    }];
  }
  const connection = connectionBanner(input);
  if (connection !== null) return [connection];
  if (input.market === "india" && input.rates?.status === "RATES_TO_REVIEW" && !input.ratesDismissed) {
    return [{
      id: "rates",
      tone: "warn",
      text: `Rates to review. ${input.rates.caveat}`.trim(),
      action: { label: "Review rates", view: "rates" },
      dismissible: true,
    }];
  }
  return [];
}

/** The note about a broker restart, shown as a chip because it is not a banner level problem. */
export function restartNote(status: LiveStatus | null): string | null {
  return status === null ? null : restartBanner(status);
}
export type PillTone = "grey" | "green" | "amber" | "red";

export interface FeedPill {
  tone: PillTone;
  text: string;
}

function brokerName(brokerId: string | null): string {
  return brokerId ? brokerId.charAt(0).toUpperCase() + brokerId.slice(1) : "";
}

/** Grey not connected, green live, amber stale, red token expired (docs/25 §3). */
export function feedPill(status: LiveStatus | null, failed: boolean): FeedPill {
  if (status === null) {
    return failed
      ? { tone: "grey", text: "Status unavailable" }
      : { tone: "grey", text: "Checking feed..." };
  }
  const name = brokerName(status.broker_id);
  const prefix = name === "" ? "" : `${name} · `;
  if (status.feed.state === "TOKEN_EXPIRED") {
    return { tone: "red", text: `${prefix}Token expired` };
  }
  if (!status.session.connected) {
    return { tone: "grey", text: `${prefix}Not connected` };
  }
  const age = status.feed.last_message_age_seconds;
  const seconds = age === null ? "" : ` · ${Math.max(0, Math.round(age))} s`;
  if (status.feed.stale) {
    return { tone: "amber", text: `${prefix}Stale${seconds}` };
  }
  if (status.feed.state === "CONNECTED") {
    return { tone: "green", text: `${prefix}Live${seconds}` };
  }
  return { tone: "amber", text: `${prefix}${status.feed.state.toLowerCase()}` };
}

export interface Gate {
  disabled: boolean;
  hint: string | null;
}

/** Server-wide writes are owner only; members see the control disabled with a hint. */
export function ownerGate(role: string | null): Gate {
  if (role === "owner") {
    return { disabled: false, hint: null };
  }
  return { disabled: true, hint: role === null ? "Checking your role..." : "Owner only" };
}

export function roleLabel(role: string | null): string {
  if (role === null) {
    return "";
  }
  return role.charAt(0).toUpperCase() + role.slice(1);
}

const CLOCK = new Intl.DateTimeFormat("en-GB", {
  timeZone: "Asia/Kolkata",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  hourCycle: "h23",
});

/** IST wall clock, 24-hour. */
export function formatClock(at: Date): string {
  return CLOCK.format(at);
}

export function killSwitchConfirm(turningOn: boolean, market: MarketId = "india"): string {
  if (market === "forex") {
    return turningOn
      ? "Turn the kill switch ON? The app refuses every new MT5 order until you turn it off, and cancels the resting orders it placed. Open positions are kept. Closing, cancelling and changing stops still work."
      : "Turn the kill switch OFF? New MT5 orders are accepted again, subject to the risk limits.";
  }
  return turningOn
    ? "Turn the kill switch ON? New entries are blocked on every paper account and OrderFlow paper run until you turn it off. Exits still run. MT5 has its own switch."
    : "Turn the kill switch OFF? New entries are allowed again on every paper account.";
}

export type ShellErrorKey = "account" | "rates" | "kill" | "killAction" | "mt5";
export type ShellErrors = Partial<Record<ShellErrorKey, string>>;
/** Which market a shell message belongs to; null shows in both. India's kill switch and rates are India's; MT5 is Forex's. */
const ERROR_MARKET: Record<ShellErrorKey, MarketId | null> = { account: null, rates: "india", kill: "india", killAction: "india", mt5: "forex" };
const ERROR_ORDER: ShellErrorKey[] = ["account", "kill", "killAction", "rates", "mt5"];

/** The shell's error line for one market: only its own messages and the shared ones. */
export function errorsFor(errors: ShellErrors, market: MarketId): string {
  return ERROR_ORDER.filter((key) => errors[key] !== undefined && (ERROR_MARKET[key] === null || ERROR_MARKET[key] === market)).map((key) => errors[key]).join(" ");
}
