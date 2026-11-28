import { ApiError } from "../api/client";
import type { TelegramConnection, TelegramReader } from "../api/telegram";

/** Pure helpers for the Telegram user-account login (B-27b, docs/27 section 9). */

export const ACCOUNT_READER_ID = "user_account";
export const OWNER_STEPS_TEXT = "Owner steps for the API id and hash: docs/27_TELEGRAM_SIGNALS.md, section 9.3.";
export const ACK_TEXT = "I have read this and I am using an account I can afford to lose";
export const CODE_TEXT = "Telegram sent a code to your Telegram app. Type it here.";
export const PASSWORD_TEXT = "Two-step verification password";
export const PASSWORD_HINT = "Used once for this login. It is not stored.";
export const CHATS_NOTE = "Only the chats you link are read. The app never sends, joins, leaves or marks anything read.";
export const DELETE_ACCOUNT_NOTE = "This also logs the app out of your Telegram account. Check Telegram → Settings → Devices afterwards.";
export const DELETE_ACCOUNT_CONNECTION_NOTE =
  `The saved login is removed, and your links, the chats seen and the message log are deleted too. This cannot be undone. ${DELETE_ACCOUNT_NOTE}`;
export const OFF_BY_OWNER = "Switched off by the owner";
export const EXPIRED_TEXT = "The login expired. Start again.";

/** The user-account reader among the offered readers, or null (the server switch is off). */
export const accountReaderOf = (readers: TelegramReader[]): TelegramReader | null =>
  readers.find((r) => r.interactive_login || r.id === ACCOUNT_READER_ID) ?? null;

export const botReaderOf = (readers: TelegramReader[]): TelegramReader | null =>
  readers.find((r) => !r.interactive_login && r.id !== ACCOUNT_READER_ID) ?? null;

export const isAccountConnection = (connection: TelegramConnection | null): boolean =>
  connection !== null && (connection.interactive_login === true || connection.reader_id === ACCOUNT_READER_ID);

/** How many seconds Telegram asked us to wait (429 TELEGRAM_WAIT), or null for any other error. */
export function waitSeconds(err: unknown): number | null {
  if (!(err instanceof ApiError) || err.code !== "TELEGRAM_WAIT") return null;
  const value = (err.details as { retry_after_seconds?: unknown } | null | undefined)?.retry_after_seconds;
  return typeof value === "number" && Number.isFinite(value) && value > 0 ? Math.ceil(value) : null;
}

/** Tries left after a wrong code or password, when the server says so. */
export function triesLeft(err: unknown): number | null {
  if (!(err instanceof ApiError)) return null;
  const value = (err.details as { tries_left?: unknown } | null | undefined)?.tries_left;
  return typeof value === "number" && Number.isInteger(value) && value >= 0 ? value : null;
}

/** The server's message as sent, with the tries left added when it does not already say so. */
export function loginErrorText(err: unknown): string {
  const message = err instanceof Error ? err.message : "Unexpected error";
  const left = triesLeft(err);
  return left === null || /tries? left/i.test(message) ? message : `${message} Tries left: ${left}.`;
}

/** "4:05" for 245 seconds. */
export function formatCountdown(seconds: number): string {
  const total = Math.max(0, Math.floor(seconds));
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, "0")}`;
}

/** A banner for an account connection that is not healthy, or null. `last_error` is outside text: plain text only. */
export function accountConnectionProblem(connection: TelegramConnection | null): string | null {
  if (connection === null || !isAccountConnection(connection)) return null;
  if (connection.reader_enabled === false) return OFF_BY_OWNER;
  if (connection.state === "unauthorized") {
    const detail = (connection.last_error ?? "").trim();
    return `Telegram ended this login (it was revoked or logged out). Log in again; your links are kept.${detail ? ` ${detail}` : ""}`;
  }
  return null;
}

/** Only an https link from the API is offered as a link. */
export const safeDocsUrl = (url: string | null | undefined): string | null => (typeof url === "string" && /^https:\/\//.test(url) ? url : null);
