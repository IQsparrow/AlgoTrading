import { useEffect, useState } from "react";
import { errorMessage } from "../../api/client";
import type { FeedInstrument } from "../../api/orderflowFeed";
import { getWallAlerts, saveWallAlerts, type WallAlertKind, type WallAlertRules, type WallAlerts } from "../../api/orderflowWalls";
import { Banner } from "../ui/Banner";
import { Button } from "../ui/Button";
import { SelectField } from "../ui/SelectField";
import { AlertList } from "./AlertList";

const POLL_MS = 5000;
const KINDS: { id: WallAlertKind; label: string }[] = [
  { id: "created", label: "A wall appeared" },
  { id: "withdrawn", label: "Withdrawn without trades" },
  { id: "reduced", label: "Reduced by trades" },
  { id: "replenished", label: "Refilled after trades" },
  { id: "migrated", label: "Moved to another price" },
];
const SCORES = [0, 40, 60, 80];
const TICKS = [50, 100, 200, 500];
const rulesOf = ({ on, kinds, min_score, max_ticks }: WallAlerts): WallAlertRules => ({ on, kinds, min_score, max_ticks });

/** The owner's alerts about walls of the live feed, sent through the app's alert service. They place no order. */
export function WallAlertsPanel({ instrument, owner }: { instrument: FeedInstrument; owner: boolean }) {
  const [saved, setSaved] = useState<WallAlerts | null>(null);
  const [draft, setDraft] = useState<WallAlertRules | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    const load = () => void getWallAlerts(controller.signal).then((next) => { if (!controller.signal.aborted) { setSaved(next); setError(""); } })
      .catch((err: unknown) => { if (!controller.signal.aborted) setError(`Could not read the alerts: ${errorMessage(err)}`); });
    load();
    const timer = window.setInterval(() => { if (document.visibilityState === "visible") load(); }, POLL_MS);
    return () => { controller.abort(); window.clearInterval(timer); };
  }, []);

  const rules = draft ?? (saved === null ? null : rulesOf(saved));
  const change = (part: Partial<WallAlertRules>) => { if (rules !== null) setDraft({ ...rules, ...part }); };
  const away = (ticks: number) => (ticks * Number(instrument.tick_size)).toFixed(instrument.tick_size.split(".")[1]?.length ?? 0);

  async function save() {
    if (rules === null) return;
    setBusy(true);
    try {
      setSaved(await saveWallAlerts(rules));
      setDraft(null);
      setError("");
    } catch (err) {
      setError(`Could not save the alerts: ${errorMessage(err)}`);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="flow-panel" aria-label="Wall alerts">
      <header className="flow-panel-head"><h3>Alerts</h3>{saved !== null && <span className="ui-field-hint">{saved.on ? "On" : "Off"}</span>}</header>
      {error !== "" && <Banner tone="danger" text={error} />}
      {saved !== null && rules !== null && (
        <>
          {owner ? (
            <>
              <fieldset className="of-layers">
                <legend>Tell me when</legend>
                {KINDS.map((kind) => (
                  <label key={kind.id}>
                    <input type="checkbox" checked={rules.kinds.includes(kind.id)}
                      onChange={(e) => change({ kinds: e.target.checked ? [...rules.kinds, kind.id] : rules.kinds.filter((k) => k !== kind.id) })} /> {kind.label}
                  </label>
                ))}
              </fieldset>
              <div className="flow-panel-head of-controls">
                <SelectField label="Score from" value={String(rules.min_score)} onValueChange={(v) => change({ min_score: Number(v) })}
                  options={[...new Set([...SCORES, rules.min_score])].sort((a, b) => a - b).map((s) => ({ value: String(s), label: s === 0 ? "Any" : String(s) }))} />
                <SelectField label="Up to this far from the price" value={String(rules.max_ticks)} onValueChange={(v) => change({ max_ticks: Number(v) })}
                  options={[...new Set([...TICKS, rules.max_ticks])].sort((a, b) => a - b).map((t) => ({ value: String(t), label: away(t) }))} />
                <label className="rates-check"><input type="checkbox" checked={rules.on} onChange={(e) => change({ on: e.target.checked })} /> Alerts on</label>
                <Button variant="primary" busy={busy} busyLabel="Saving" disabled={draft === null || (rules.on && rules.kinds.length === 0)} onClick={() => void save()}>Save alerts</Button>
              </div>
            </>
          ) : <p className="ui-field-hint">The owner sets these alerts.</p>}
          <AlertList label="Latest alerts" channels={saved.channels} raised={saved.raised} limit={`at most one of each kind in ${Math.round(saved.throttle_seconds / 60)} minutes`} />
        </>
      )}
    </section>
  );
}
