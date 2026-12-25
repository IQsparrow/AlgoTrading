import { useCallback, useEffect, useRef, useState } from "react";
import { errorMessage } from "../../api/client";
import { getDataHealth, getRecordingFaults, getRecordings, pinRecording, switchRecording, type DataHealth, type Recording, type RecordingFault, type Recordings } from "../../api/orderflowRecording";
import { istClock, istDay, sizeText } from "../../lib/orderflow";
import type { PillTone } from "../../lib/shell";
import { Badge } from "../ui/Badge";
import { Banner } from "../ui/Banner";
import { Button } from "../ui/Button";
import { DataTable } from "../ui/DataTable";
import { InlineNote } from "../ui/InlineNote";
import { StatusPill } from "../ui/StatusPill";
import { FaultTable } from "./faults";

const POLL_MS = 5000;
const STATUS: Record<Recording["status"], { text: string; tone: PillTone }> = {
  recording: { text: "Recording", tone: "green" },
  ended: { text: "Ended", tone: "grey" },
  interrupted: { text: "Interrupted", tone: "amber" },
  failed: { text: "Failed", tone: "red" },
};
const count = (value: number) => value.toLocaleString("en-IN");
const when = (iso: string) => `${istDay(iso)}, ${istClock(iso)}`;
const kept = (days: number) => (days === 0 ? "until you delete them" : days === 1 ? "1 day" : `${days} days`);

/** Recording of the feed, the disk it needs and what is stored (OF-603). It also works while the feed is stopped. */
export function DataHealthTab({ owner }: { owner: boolean }) {
  const [health, setHealth] = useState<DataHealth | null>(null);
  const [stored, setStored] = useState<Recordings | null>(null);
  const [error, setError] = useState("");
  const [actionError, setActionError] = useState("");
  const [busy, setBusy] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const [faults, setFaults] = useState<{ id: string; rows: RecordingFault[] } | null>(null);
  const [faultsError, setFaultsError] = useState("");
  // An answer asked for before a button was pressed must not overwrite the answer to the button.
  const turn = useRef(0);

  const load = useCallback((signal?: AbortSignal) => {
    const mine = turn.current;
    return Promise.all([getDataHealth(signal), getRecordings(signal)]).then(([nextHealth, nextStored]) => {
      if (mine !== turn.current || signal?.aborted) return;
      setHealth(nextHealth);
      setStored(nextStored);
      setError("");
    }).catch((err: unknown) => { if (!signal?.aborted && mine === turn.current) setError(errorMessage(err)); });
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void load(controller.signal);
    const timer = window.setInterval(() => { if (document.visibilityState === "visible") void load(controller.signal); }, POLL_MS);
    return () => { controller.abort(); window.clearInterval(timer); };
  }, [load]);

  const openFaults = stored?.recordings.find((r) => r.id === open)?.faults;
  useEffect(() => {
    if (open === null) return;
    const controller = new AbortController();
    getRecordingFaults(open, controller.signal).then((rows) => { setFaults({ id: open, rows }); setFaultsError(""); })
      .catch((err: unknown) => { if (!controller.signal.aborted) setFaultsError(errorMessage(err)); });
    return () => controller.abort();
  }, [open, openFaults]); // read again when the running recording has a new one

  async function act(name: string, run: () => Promise<unknown>) {
    setBusy(name);
    turn.current += 1;
    try {
      await run();
      setActionError("");
    } catch (err) {
      setActionError(errorMessage(err));
    } finally {
      turn.current += 1;
      await load();
      setBusy("");
    }
  }

  if (health === null || stored === null) {
    return error !== "" ? <Banner tone="danger" text={`Could not read the recordings: ${error}`} /> : <p className="ui-field-hint" role="status">Loading the recordings…</p>;
  }
  const { disk, keep_days: keep } = health;
  const { on, current } = stored;
  const running = current?.status === "recording";
  const failed = current?.status === "failed" ? current : null;
  const state = running ? STATUS.recording : failed ? STATUS.failed : on ? { text: "Waiting for the feed", tone: "amber" as const } : { text: "Off", tone: "grey" as const };
  const opened = stored.recordings.find((r) => r.id === open);

  return (
    <>
      {error !== "" && <Banner tone="danger" text={`Could not read the recordings: ${error}. The numbers below are old.`} />}
      {actionError !== "" && <Banner tone="danger" text={actionError} onDismiss={() => setActionError("")} />}
      {failed && <InlineNote tone="danger" text={`The recording ended: ${failed.end_reason}. The live screens go on.`} />}
      {running && current.error !== "" && <InlineNote tone="warn" text={`Minutes wait in memory: ${current.error}. The raw files go on.`} />}
      {disk.state !== "ok" && (
        <InlineNote tone={disk.state === "stop" ? "danger" : "warn"} text={disk.state === "stop"
          ? `Only ${sizeText(disk.free_bytes)} of disk space is left. Nothing is recorded below ${sizeText(disk.stop_below_bytes)}.`
          : `${sizeText(disk.free_bytes)} of disk space is left. Recording ends below ${sizeText(disk.stop_below_bytes)}.`} />
      )}

      <section className="flow-panel" aria-label="Recording">
        <header className="flow-panel-head">
          <h3>Recording</h3>
          <StatusPill tone={state.tone}>{state.text}</StatusPill>
          {owner && failed && on && <Button busy={busy === "switch"} onClick={() => void act("switch", () => switchRecording(true))}>Record again</Button>}
          {owner && (on
            ? <Button busy={busy === "switch"} busyLabel="Switching off" onClick={() => void act("switch", () => switchRecording(false))}>Switch off</Button>
            : <Button variant="primary" busy={busy === "switch"} busyLabel="Switching on" onClick={() => void act("switch", () => switchRecording(true))}>Switch on</Button>)}
        </header>
        <dl className="flow-summary is-three">
          <div><dt>Order book updates</dt><dd className="ui-number">{current ? count(current.rows.depth) : "–"}</dd></div>
          <div><dt>Trades</dt><dd className="ui-number">{current ? count(current.rows.trade) : "–"}</dd></div>
          <div><dt>Last write (IST)</dt><dd className="ui-number">{current?.last_write_at ? istClock(current.last_write_at, true) : "–"}</dd></div>
          <div><dt>Free disk space</dt><dd className="ui-number">{sizeText(disk.free_bytes)}</dd></div>
          <div><dt>Raw files</dt><dd className="ui-number">{`${sizeText(health.stored.file_bytes)} in ${count(health.stored.files)}`}</dd></div>
          <div><dt>Database</dt><dd className="ui-number">{health.stored.database_bytes === null ? "–" : sizeText(health.stored.database_bytes)}</dd></div>
        </dl>
        <p className="ui-field-hint">{on ? "The feed is recorded whenever it runs, also after a server restart." : "Nothing is stored while this is off."}
          {` Raw events are kept ${kept(keep.raw)}, the heatmap by the second ${kept(keep.heatmap)}, minutes ${kept(keep.totals)}. A pinned recording is never cleaned up.`}</p>
      </section>

      <section className="flow-panel" aria-label="Recordings">
        <header className="flow-panel-head"><h3>Recordings</h3></header>
        <DataTable label="Recordings" dense rows={stored.recordings} rowKey={(r) => r.id} emptyMessage="Nothing is recorded yet." columns={[
          { key: "start", label: "Start (IST)", render: (r) => when(r.started_at) },
          { key: "end", label: "End (IST)", render: (r) => (r.ended_at === null ? "–" : when(r.ended_at)) },
          { key: "contract", label: "Contract", render: (r) => <>{r.instrument_id.split(":")[1]} {r.simulated && <Badge variant="synthetic">SYNTHETIC</Badge>}</> },
          { key: "state", label: "State", render: (r) => <StatusPill tone={STATUS[r.status].tone}>{STATUS[r.status].text}</StatusPill> },
          { key: "trades", label: "Trades", numeric: true, render: (r) => count(r.trades) },
          { key: "size", label: "Files", numeric: true, render: (r) => sizeText(r.file_bytes) },
          { key: "reason", label: "Why it ended", optional: true, render: (r) => r.end_reason || "–" },
          { key: "minutes", label: "Minutes", numeric: true, optional: true, render: (r) => count(r.minutes) },
          { key: "book", label: "Seconds of book", numeric: true, optional: true, render: (r) => count(r.book_seconds) },
          { key: "faults", label: "Faults", pinned: true, render: (r) => (r.faults === 0 ? "None" : (
            <button type="button" className="link-button" aria-pressed={open === r.id} aria-label={`Faults of the recording from ${when(r.started_at)}`} onClick={() => setOpen(open === r.id ? null : r.id)}>{count(r.faults)}</button>)) },
          { key: "pin", label: "Keep", pinned: true, render: (r) => (owner ? (
            <button type="button" className="link-button" disabled={busy !== ""} aria-pressed={r.pinned} aria-label={`${r.pinned ? "Unpin" : "Pin"} the recording from ${when(r.started_at)}`}
              onClick={() => void act(r.id, () => pinRecording(r.id, !r.pinned))}>{r.pinned ? "Unpin" : "Pin"}</button>) : r.pinned ? "Pinned" : "–") },
        ]} />
        {opened && (
          <>
            <h3>{`Faults of the recording from ${when(opened.started_at)}`}</h3>
            {faultsError !== "" ? <InlineNote tone="danger" text={`Could not read the faults: ${faultsError}`} />
              : <FaultTable label="Faults of the recording" days faults={faults?.id === open ? faults.rows : []} empty={faults?.id === open ? "No fault." : "Loading…"} />}
          </>
        )}
        <p className="ui-field-hint">A trade counts here once its minute is over, a file once its hour is over or the recording ends. Lost trades are fetched again from the exchange where it still has them; lost order book updates cannot be.</p>
      </section>
    </>
  );
}
