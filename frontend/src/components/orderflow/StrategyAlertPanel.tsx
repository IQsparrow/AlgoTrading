import { useEffect, useState } from "react";
import { errorMessage } from "../../api/client";
import { getStrategyAlert, saveStrategyAlert, type StrategyAlert } from "../../api/orderflowStrategy";
import { istClock } from "../../lib/orderflow";
import { Banner } from "../ui/Banner";
import { Button } from "../ui/Button";
import { AlertList } from "./AlertList";

const POLL_MS = 5000;

/** The owner's alert for one strategy version on the live feed. It sends a message and places no order. */
export function StrategyAlertPanel({ owner, chosen }: { owner: boolean; chosen: { versionId: string; name: string } | null }) {
  const [saved, setSaved] = useState<StrategyAlert | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    const load = () => void getStrategyAlert(controller.signal).then((next) => { if (!controller.signal.aborted) { setSaved(next); setError(""); } })
      .catch((err: unknown) => { if (!controller.signal.aborted) setError(`Could not read the alert: ${errorMessage(err)}`); });
    load();
    const timer = window.setInterval(() => { if (document.visibilityState === "visible") load(); }, POLL_MS);
    return () => { controller.abort(); window.clearInterval(timer); };
  }, []);

  async function save(versionId: string | null) {
    setBusy(true);
    try {
      setSaved(await saveStrategyAlert(versionId));
      setError("");
    } catch (err) {
      setError(`Could not save the alert: ${errorMessage(err)}`);
    } finally {
      setBusy(false);
    }
  }

  const on = saved !== null && saved.version_id !== null;
  return (
    <section className="flow-panel" aria-label="Strategy alert">
      <header className="flow-panel-head"><h3>Alert</h3>{saved !== null && <span className="ui-field-hint">{on ? "On" : "Off"}</span>}</header>
      {error !== "" && <Banner tone="danger" text={error} />}
      {saved !== null && (
        <>
          <p>
            {on
              ? <>Watching <strong>{saved.name} v{saved.version}</strong> on the live feed. {saved.checked === null ? "No bar has been checked yet." : `Last bar checked: the one that ended at ${istClock(saved.checked)} IST.`}</>
              : "One strategy version can alert when its entry rules come to hold at the end of a bar on the live feed."}
          </p>
          {owner ? (
            <div className="studio-leg-actions">
              {chosen !== null && chosen.versionId !== saved.version_id && <Button variant="primary" busy={busy} busyLabel="Saving" onClick={() => void save(chosen.versionId)}>{`Alert me for ${chosen.name}`}</Button>}
              {on && <Button busy={busy} busyLabel="Saving" onClick={() => void save(null)}>Turn off</Button>}
            </div>
          ) : <p className="ui-field-hint">The owner sets this alert.</p>}
          <AlertList label="Latest strategy alerts" channels={saved.channels} raised={saved.raised}
            limit={`at most one for long and one for short in ${Math.round(saved.throttle_seconds / 60)} minutes`} />
        </>
      )}
    </section>
  );
}
