import type { FlattradeStatus } from "../api/broker";

export const LIVE_MODE = "paper-live";
export const LIVE_POLL_MS = 3000; // open live accounts refresh P&L at mark (docs/20 s5)
export const STATUS_POLL_MS = 2500; // connection and feed status

export interface LiveBanner {
  show: boolean;
  text: string;
}

const NO_BANNER: LiveBanner = { show: false, text: "" };

/** What is blocking new live entries, if anything (D77, D81). Exits are not blocked here. */
export function reconnectBanner(status: FlattradeStatus | null): LiveBanner {
  if (status === null) {
    return NO_BANNER;
  }
  if (!status.session.connected || status.feed.state === "TOKEN_EXPIRED") {
    return { show: true, text: "Reconnect Flattrade: no valid session. New entries are blocked." };
  }
  if (status.feed.stale) {
    return {
      show: true,
      text: "Feed stale: no message within the limit. New entries are blocked.",
    };
  }
  return NO_BANNER;
}

/** Seconds since the last message, measured by the server clock (the feed's own clock). */
export function feedLag(ageSeconds: number | null): string {
  if (ageSeconds === null) {
    return "no message yet";
  }
  return `${Math.max(0, Math.round(ageSeconds))} s ago`;
}

export function liveModeBadge(mode: string): string | null {
  return mode === LIVE_MODE ? "LIVE PAPER" : null;
}

/** Live deployments are stepped by the feed runner only (the server refuses a manual step). */
export function canManuallyStep(mode: string): boolean {
  return mode !== LIVE_MODE;
}

/** The one-line result of the login redirect, read from the URL the callback sent us to. */
export function callbackNotice(search: string): string | null {
  const params = new URLSearchParams(search);
  const outcome = params.get("flattrade");
  if (outcome === "connected") {
    return "Flattrade connected for today.";
  }
  if (outcome === "error") {
    return params.get("message") ?? "Flattrade login failed.";
  }
  if (outcome === "missing-code") {
    return "Flattrade did not return a login code.";
  }
  return null;
}
