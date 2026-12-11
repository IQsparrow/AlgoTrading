import type { LiveStatus } from "../api/connections";
import type { InstrumentQuote } from "../api/market";
import type { Instrument } from "../api/types";
import { todayIst } from "./chain";
import { formatMoney } from "./format";
import { placeHash, placeOf } from "./nav";
import type { PillTone } from "./shell";

/** Shown for any value the broker did not send; never a zero. */
export const EMPTY = "—";

/** Where the owner logs in to the broker (Settings > Connections > Flattrade). */
export const CONNECTIONS_HASH = placeHash(placeOf("india", "settings", "connections", "flattrade"));

export type SessionKind = "connected" | "expired" | "none" | "unknown";

export interface SessionState {
  kind: SessionKind;
  /** For the Connections screen: "connected until 13 Dec 08:30 IST", "expired", "not logged in today". */
  text: string;
  /** For the header chip. */
  chip: string;
  tone: PillTone;
}

const TIME = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
const DAY = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Kolkata", day: "2-digit", month: "short" });

/** "08:30 IST", or "13 Dec 08:30 IST" when the instant is not today in India. */
export function istUntil(iso: string, now: Date): string {
  const at = new Date(iso);
  const day = todayIst(at) === todayIst(now) ? "" : `${DAY.format(at)} `;
  return `${day}${TIME.format(at)} IST`;
}

/** The broker session in words: connected until a time, expired, or not logged in today. */
export function sessionState(status: LiveStatus | null, failed = false, now: Date = new Date()): SessionState {
  if (status === null) {
    const text = failed ? "status unavailable" : "checking...";
    return { kind: "unknown", text, chip: failed ? "Session unknown" : "Checking session...", tone: "grey" };
  }
  const expiresMs = status.session.expires_at === null ? Number.NaN : Date.parse(status.session.expires_at);
  const lapsed = status.session.connected && !Number.isNaN(expiresMs) && expiresMs <= now.getTime();
  if (status.feed.state === "TOKEN_EXPIRED" || lapsed) {
    return { kind: "expired", text: "expired, log in again", chip: "Session expired", tone: "red" };
  }
  if (!status.session.connected) {
    return { kind: "none", text: "not logged in today", chip: "Not logged in today", tone: "grey" };
  }
  if (status.session.expires_at === null || Number.isNaN(expiresMs)) {
    return { kind: "connected", text: "connected (expiry not reported)", chip: "Session connected", tone: "green" };
  }
  const until = istUntil(status.session.expires_at, now);
  return { kind: "connected", text: `connected until ${until}`, chip: `Session until ${until.replace(" IST", "")}`, tone: "green" };
}

/** True when the server answered and there is no usable broker session: screens that need one wait. */
export function sessionMissing(status: LiveStatus | null, now: Date = new Date()): boolean {
  const kind = sessionState(status, false, now).kind;
  return kind === "none" || kind === "expired";
}

/**
 * Why the live feed is in its state, in plain words. A newer server sends its own reason (it knows whether the feed
 * supervisor runs), which wins; otherwise the words come from the feed state.
 */
export function feedReason(status: LiveStatus): string {
  const { state, stale, last_message_age_seconds: age, reason } = status.feed;
  if (typeof reason === "string" && reason.trim() !== "") return reason.trim();
  if (state === "IDLE") return "Live feed not started on the server (LIVE_FEED_ENABLED is off or the server needs a restart)";
  if (state === "NO_TOKEN") return "waiting for login";
  if (state === "BACKOFF") return "reconnecting";
  if (state === "CONNECTING") return "connecting";
  if (state === "TOKEN_EXPIRED") return "session expired, log in again";
  if (state === "STOPPED") return "stopped";
  if (state === "CONNECTED") {
    if (stale) return "connected, no ticks";
    return age === null ? "connected" : `connected, last tick ${Math.max(0, Math.round(age))} s ago`;
  }
  return state.toLowerCase();
}

/**
 * The exchange code on the broker's wire, as the server derives it (backend app/live/master.py nse_venue):
 * NSE derivatives are NFO, BSE derivatives BFO, everything else its own exchange.
 */
export function wireExchange(instrument: Pick<Instrument, "segment" | "exchange">): string {
  if (instrument.segment === "FUT" || instrument.segment === "OPT") return instrument.exchange === "BSE" ? "BFO" : "NFO";
  return instrument.exchange;
}

/**
 * The current-month future among listed instruments: a future with a broker token whose expiry is the first on or
 * after today (IST). Synthetic futures (no token) are skipped. Null when none is listed.
 */
export function pickCurrentFuture(instruments: Instrument[], today: string): Instrument | null {
  const live = instruments
    .filter((i) => i.segment === "FUT" && Boolean(i.instrument_token) && typeof i.expiry_date === "string" && i.expiry_date >= today)
    .sort((a, b) => (a.expiry_date as string).localeCompare(b.expiry_date as string));
  return live[0] ?? null;
}

/** One watch-list price, or the dash. Strings from the server are only formatted, never computed. */
export function priceText(value: string | null | undefined): string {
  return value === null || value === undefined || value === "" ? EMPTY : formatMoney(value, 2);
}

/** "1.2 s" since the last tick, or the dash. */
export function tickAge(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds)) return EMPTY;
  const value = Math.max(0, seconds);
  return `${value < 10 ? value.toFixed(1) : String(Math.round(value))} s`;
}

export interface QuoteCell {
  quote: InstrumentQuote | null;
  error: string | null;
}

/** The short per-row note (and its full text for the tooltip), or null when the quote is fresh. */
export function quoteNote(cell: QuoteCell | undefined, sessionGone: boolean): { text: string; title: string } | null {
  if (sessionGone) return { text: "not connected", title: "No broker session: log in on Connections." };
  if (cell === undefined) return null;
  if (cell.error !== null) {
    const full = cell.error;
    if (/no broker token/i.test(full)) return { text: "no live quote", title: full };
    if (/not connected|no session|log ?in|token expired|session/i.test(full)) return { text: "not connected", title: full };
    return { text: "no quote", title: full };
  }
  if (cell.quote?.dropped) return { text: "dropped", title: "This instrument was unsubscribed earlier to stay under the live subscription limit; this read subscribed it again." };
  if (cell.quote?.stale) return { text: "stale", title: "No fresh tick within the feed limit." };
  if (cell.quote?.subscribed === false) return { text: "not streamed", title: cell.quote.subscription_note ?? "Answered from one REST quote; every stream slot is in use." };
  return null;
}
