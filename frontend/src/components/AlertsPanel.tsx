import { useEffect, useState } from "react";
import { getAlertStatus, sendTestAlert } from "../api/alerts";
import type { AlertStatus } from "../api/types";
import { statusLine, testOutcome, type Tone } from "../lib/alerts";

/** Alert channels (Q5): what is configured, and a button that sends one test alert. */
export function AlertsPanel() {
  const [status, setStatus] = useState<AlertStatus | null>(null);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ tone: Tone; text: string } | null>(null);

  useEffect(() => {
    let cancelled = false;
    getAlertStatus()
      .then((s) => !cancelled && setStatus(s))
      .catch(() => !cancelled && setStatus({ channels: [], throttle_seconds: 300, daily_summary: false }));
    return () => {
      cancelled = true;
    };
  }, []);

  async function onTest() {
    setBusy(true);
    try {
      setResult(testOutcome(await sendTestAlert()));
    } catch (error) {
      setResult({ tone: "error", text: error instanceof Error ? error.message : "Test failed" });
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="paper-section" aria-label="Alerts">
      <div className="paper-head">
        <h2>Alerts</h2>
        <button type="button" onClick={() => void onTest()} disabled={busy}>
          {busy ? "Sending..." : "Send test alert"}
        </button>
      </div>
      <p className="muted small">{statusLine(status)}</p>
      {result !== null && (
        <p role="status" className={result.tone === "error" ? "paper-tone-down" : undefined}>
          {result.text}
        </p>
      )}
    </section>
  );
}
