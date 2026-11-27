import { useCallback, useEffect, useState } from "react";
import { getAlertStatus, sendTestAlert } from "../api/alerts";
import type { AlertStatus } from "../api/types";
import { statusLine, testOutcome, type Tone } from "../lib/alerts";
import { ownerGate } from "../lib/shell";
import { Banner } from "./ui/Banner";
import { Button } from "./ui/Button";

/** Alert channels (Q5): what is configured, and a button that sends one test alert (owner only). */
export function AlertsPanel({ role = null }: { role?: string | null }) {
  const [status, setStatus] = useState<AlertStatus | null>(null);
  const [loadError, setLoadError] = useState("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ tone: Tone; text: string } | null>(null);
  const gate = ownerGate(role);

  const load = useCallback(() => {
    setLoadError("");
    getAlertStatus()
      .then(setStatus)
      .catch((error: unknown) => setLoadError(error instanceof Error ? error.message : "Could not load alert status"));
  }, []);

  useEffect(() => load(), [load]);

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
    <section className="ui-card alerts-card" aria-label="Alerts">
      <div className="deployment-page-head">
        <h2>Alerts</h2>
        <div className="alerts-action">
          <Button onClick={() => void onTest()} busy={busy} busyLabel="Sending..." disabled={gate.disabled} title={gate.hint ?? undefined}>
            Send test alert
          </Button>
          {gate.hint !== null && <span className="ui-field-hint">{gate.hint}</span>}
        </div>
      </div>
      {loadError !== "" && <Banner tone="danger" text={loadError} action={{ label: "Retry", onClick: load }} />}
      {loadError === "" && status === null && <p className="ui-field-hint" role="status">Loading alert channels...</p>}
      {status !== null && <p className="ui-field-hint">{statusLine(status)}</p>}
      {result !== null && <Banner tone={result.tone === "error" ? "danger" : "info"} text={result.text} />}
    </section>
  );
}
