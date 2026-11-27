import type { AlertStatus, AlertTestResponse } from "../api/types";

export type Tone = "ok" | "error" | "none";

const NAMES: Record<string, string> = { telegram: "Telegram", email: "Email" };

export function channelName(name: string): string {
  return NAMES[name] ?? name;
}

/** "5 min" for a whole number of minutes, otherwise seconds. */
export function throttleLabel(seconds: number): string {
  return seconds >= 60 && seconds % 60 === 0 ? `${seconds / 60} min` : `${seconds} s`;
}

/** What is configured, in one line. Nothing secret is shown. */
export function statusLine(status: AlertStatus | null): string {
  if (status === null) {
    return "Checking alert channels...";
  }
  if (status.channels.length === 0) {
    return "No alert channel is configured. Set TELEGRAM_* or SMTP_* in .env and restart the backend.";
  }
  const names = status.channels.map(channelName).join(" and ");
  const summary = status.daily_summary ? "daily summary on" : "daily summary off";
  return `${names} on. Repeats limited to one per ${throttleLabel(status.throttle_seconds)}; ${summary}.`;
}

/** The result of the test button: a tone for the colour and one line of text. */
export function testOutcome(response: AlertTestResponse): { tone: Tone; text: string } {
  if (!response.configured || response.results.length === 0) {
    return { tone: "none", text: "Nothing was sent: no alert channel is configured." };
  }
  const failed = response.results.filter((r) => !r.ok);
  if (failed.length === 0) {
    const names = response.results.map((r) => channelName(r.channel)).join(" and ");
    return { tone: "ok", text: `Test alert sent on ${names}.` };
  }
  const reasons = failed.map((r) => `${channelName(r.channel)}: ${r.error || "failed"}`).join("; ");
  const sent = response.results.length - failed.length;
  return { tone: "error", text: `${sent} of ${response.results.length} sent. Failed: ${reasons}` };
}
