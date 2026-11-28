import { describe, expect, it } from "vitest";
import { ApiError } from "../api/client";
import type { TelegramConnection, TelegramReader } from "../api/telegram";
import { accountConnectionProblem, accountReaderOf, botReaderOf, formatCountdown, isAccountConnection, loginErrorText, safeDocsUrl, triesLeft, waitSeconds } from "./telegramLogin";

const reader = (id: string, interactive: boolean): TelegramReader => ({ id, name: id, fields: [], reads: "", interactive_login: interactive, docs_url: null, notes: "" });
const connection = (over: Partial<TelegramConnection> = {}): TelegramConnection => ({
  id: "c", reader_id: "user_account", reader_name: "", account_key: "", account_name: "", secrets_set: [], secrets_readable: true, state: "ok", last_error: null,
  last_poll_at: null, last_ok_at: null, retry_at: null, created_at: "", updated_at: "", interactive_login: true, reader_enabled: true, ...over,
});

describe("readers", () => {
  it("finds the account reader only when it is listed, and the bot reader beside it", () => {
    expect(accountReaderOf([reader("bot_api", false)])).toBeNull();
    expect(accountReaderOf([reader("bot_api", false), reader("user_account", true)])?.id).toBe("user_account");
    expect(botReaderOf([reader("user_account", true), reader("bot_api", false)])?.id).toBe("bot_api");
    expect(botReaderOf([])).toBeNull();
  });

  it("tells an account connection from a bot connection", () => {
    expect(isAccountConnection(connection())).toBe(true);
    expect(isAccountConnection(connection({ reader_id: "bot_api", interactive_login: false }))).toBe(false);
    expect(isAccountConnection(null)).toBe(false);
  });
});

describe("errors", () => {
  it("reads the wait Telegram asked for, rounded up, and nothing from other errors", () => {
    expect(waitSeconds(new ApiError(429, "TELEGRAM_WAIT", "wait", { retry_after_seconds: 12 }))).toBe(12);
    expect(waitSeconds(new ApiError(429, "TELEGRAM_WAIT", "wait", { retry_after_seconds: 1.2 }))).toBe(2);
    expect(waitSeconds(new ApiError(429, "TELEGRAM_WAIT", "wait", { retry_after_seconds: 0 }))).toBeNull();
    expect(waitSeconds(new ApiError(429, "TELEGRAM_WAIT", "wait"))).toBeNull();
    expect(waitSeconds(new ApiError(422, "VALIDATION_ERROR", "bad", { retry_after_seconds: 5 }))).toBeNull();
    expect(waitSeconds(new Error("x"))).toBeNull();
  });

  it("adds the tries left to the message once, and keeps the message as sent otherwise", () => {
    expect(triesLeft(new ApiError(422, "VALIDATION_ERROR", "m", { tries_left: 2 }))).toBe(2);
    expect(triesLeft(new ApiError(422, "VALIDATION_ERROR", "m", { tries_left: "2" }))).toBeNull();
    expect(loginErrorText(new ApiError(422, "VALIDATION_ERROR", "Wrong code.", { tries_left: 2 }))).toBe("Wrong code. Tries left: 2.");
    expect(loginErrorText(new ApiError(422, "VALIDATION_ERROR", "Wrong code. 2 tries left.", { tries_left: 2 }))).toBe("Wrong code. 2 tries left.");
    expect(loginErrorText(new ApiError(409, "TELEGRAM_USER_READER_OFF", "Switched off."))).toBe("Switched off.");
    expect(loginErrorText("boom")).toBe("Unexpected error");
  });

  it("formats a countdown as minutes and seconds", () => {
    expect(formatCountdown(300)).toBe("5:00");
    expect(formatCountdown(65)).toBe("1:05");
    expect(formatCountdown(0)).toBe("0:00");
    expect(formatCountdown(-4)).toBe("0:00");
  });
});

describe("connection problems and links", () => {
  it("names a switched-off reader and a revoked session, and nothing for a healthy or bot connection", () => {
    expect(accountConnectionProblem(connection({ reader_enabled: false }))).toBe("Switched off by the owner");
    expect(accountConnectionProblem(connection({ state: "unauthorized", last_error: "gone" }))).toContain("Log in again; your links are kept. gone");
    expect(accountConnectionProblem(connection({ state: "unauthorized" }))).toBe("Telegram ended this login (it was revoked or logged out). Log in again; your links are kept.");
    expect(accountConnectionProblem(connection())).toBeNull();
    expect(accountConnectionProblem(connection({ reader_id: "bot_api", interactive_login: false, state: "unauthorized" }))).toBeNull();
    expect(accountConnectionProblem(null)).toBeNull();
  });

  it("offers only an https link", () => {
    expect(safeDocsUrl("https://my.telegram.org")).toBe("https://my.telegram.org");
    expect(safeDocsUrl("http://my.telegram.org")).toBeNull();
    expect(safeDocsUrl("javascript:alert(1)")).toBeNull();
    expect(safeDocsUrl(null)).toBeNull();
  });
});
