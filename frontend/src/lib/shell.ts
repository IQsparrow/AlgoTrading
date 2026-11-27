import type { LiveStatus } from "../api/connections";
import type { RatesMeta } from "../api/rates";
import { restartBanner } from "./connections";
import { LIVE_MODE } from "./live";
import type { ViewId } from "./nav";

export type Tone = "danger" | "warn" | "info";

export interface Banner {
  id: "kill-switch" | "feed" | "restart" | "rates";
  tone: Tone;
  text: string;
  action?: { label: string; view: ViewId };
  dismissible: boolean;
}

export interface BannerInput {
  killSwitchOn: boolean;
  status: LiveStatus | null;
  rates: RatesMeta | null;
  ratesDismissed: boolean;
}

/** Banners in the order docs/25 §3 stacks them: kill switch, feed, restart, rates. */
export function selectBanners(input: BannerInput): Banner[] {
  const banners: Banner[] = [];
  if (input.killSwitchOn) {
    banners.push({
      id: "kill-switch",
      tone: "danger",
      text: "Kill switch is on: no new entries on any paper account. Exits still run.",
      dismissible: false,
    });
  }
  const { status } = input;
  if (status !== null) {
    if (status.feed.state === "TOKEN_EXPIRED") {
      banners.push({
        id: "feed",
        tone: "danger",
        text: "Token expired: log in to the broker again. New entries are blocked.",
        action: { label: "Open Connections", view: "connections" },
        dismissible: false,
      });
    } else if (status.session.connected && status.feed.stale) {
      const age = status.feed.last_message_age_seconds;
      const since = age === null ? "within the limit" : `for ${Math.round(age)} s`;
      banners.push({
        id: "feed",
        tone: "warn",
        text: `Feed halt: no message ${since}. New entries are blocked.`,
        action: { label: "Open Connections", view: "connections" },
        dismissible: false,
      });
    }
    const restart = restartBanner(status);
    if (restart !== null) {
      banners.push({ id: "restart", tone: "info", text: restart, dismissible: false });
    }
  }
  if (input.rates?.status === "RATES_TO_REVIEW" && !input.ratesDismissed) {
    banners.push({
      id: "rates",
      tone: "warn",
      text: `Rates to review. ${input.rates.caveat}`.trim(),
      action: { label: "Review rates", view: "rates" },
      dismissible: true,
    });
  }
  return banners;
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

export interface ModeBadge {
  variant: "paper" | "live-paper";
  text: string;
}

/** PAPER always; LIVE PAPER while a paper-live deployment is enabled. */
export function modeBadge(deployments: { mode: string; enabled: boolean }[]): ModeBadge {
  const live = deployments.some((d) => d.enabled && d.mode === LIVE_MODE);
  return live ? { variant: "live-paper", text: "LIVE PAPER" } : { variant: "paper", text: "PAPER" };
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

export function killSwitchConfirm(turningOn: boolean): string {
  return turningOn
    ? "Turn the kill switch ON? New entries are blocked on every paper account until you turn it off. Exits still run."
    : "Turn the kill switch OFF? New entries are allowed again on every paper account.";
}
