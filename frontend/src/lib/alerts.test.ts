import { describe, expect, it } from "vitest";
import { channelName, statusLine, testOutcome, throttleLabel } from "./alerts";

describe("statusLine", () => {
  it("says it is checking before the status arrives", () => {
    expect(statusLine(null)).toBe("Checking alert channels...");
  });

  it("tells you how to turn a channel on when none is set", () => {
    const text = statusLine({ channels: [], throttle_seconds: 300, daily_summary: false });
    expect(text).toContain("No alert channel is configured");
    expect(text).toContain(".env");
  });

  it("names the channels, the repeat limit and the summary setting", () => {
    expect(
      statusLine({ channels: ["telegram", "email"], throttle_seconds: 300, daily_summary: true }),
    ).toBe("Telegram and Email on. Repeats limited to one per 5 min; daily summary on.");
    expect(
      statusLine({ channels: ["telegram"], throttle_seconds: 90, daily_summary: false }),
    ).toBe("Telegram on. Repeats limited to one per 90 s; daily summary off.");
  });
});

describe("testOutcome", () => {
  it("reports nothing sent when no channel is configured", () => {
    expect(testOutcome({ configured: false, results: [] })).toEqual({
      tone: "none",
      text: "Nothing was sent: no alert channel is configured.",
    });
  });

  it("reports success on every channel", () => {
    const outcome = testOutcome({
      configured: true,
      results: [
        { channel: "telegram", ok: true, error: "" },
        { channel: "email", ok: true, error: "" },
      ],
    });
    expect(outcome).toEqual({ tone: "ok", text: "Test alert sent on Telegram and Email." });
  });

  it("reports a partial failure with the reason and how many were sent", () => {
    const outcome = testOutcome({
      configured: true,
      results: [
        { channel: "telegram", ok: true, error: "" },
        { channel: "email", ok: false, error: "email: SMTPAuthenticationError" },
      ],
    });
    expect(outcome.tone).toBe("error");
    expect(outcome.text).toBe("1 of 2 sent. Failed: Email: email: SMTPAuthenticationError");
  });

  it("falls back to a plain word when a failure has no reason", () => {
    const outcome = testOutcome({
      configured: true,
      results: [{ channel: "telegram", ok: false, error: "" }],
    });
    expect(outcome.text).toBe("0 of 1 sent. Failed: Telegram: failed");
  });
});

describe("labels", () => {
  it("knows the two channels and passes an unknown name through", () => {
    expect(channelName("telegram")).toBe("Telegram");
    expect(channelName("email")).toBe("Email");
    expect(channelName("slack")).toBe("slack");
  });

  it("shows whole minutes as minutes and the rest as seconds", () => {
    expect(throttleLabel(300)).toBe("5 min");
    expect(throttleLabel(60)).toBe("1 min");
    expect(throttleLabel(90)).toBe("90 s");
    expect(throttleLabel(30)).toBe("30 s");
  });
});
