import { useState, type FormEvent } from "react";
import { apiRequest, errorMessage } from "../api/client";
import type { IngestJob, Timeframe } from "../api/types";
import { istDateEndIso, istDateStartIso } from "../lib/candles";
import { ownerGate } from "../lib/shell";

const INGEST_FROM = "2000-01-01";
const INGEST_TO = "2099-12-31";

interface Props {
  instrumentId: string;
  timeframe: Timeframe;
  onIngested: () => void;
  /** Importing bars writes server data, so it is owner only. */
  role?: string | null;
}

export function IngestPanel({ instrumentId, timeframe, onIngested, role = null }: Props) {
  const gate = ownerGate(role);
  const [from, setFrom] = useState(INGEST_FROM);
  const [to, setTo] = useState(INGEST_TO);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!instrumentId) {
      return;
    }
    setBusy(true);
    setMessage(null);
    try {
      const job = await apiRequest<IngestJob>("/api/v1/data/ingest", {
        method: "POST",
        body: JSON.stringify({
          source: "csv",
          instrument_id: instrumentId,
          timeframe,
          from: istDateStartIso(from),
          to: istDateEndIso(to),
        }),
      });
      if (job.status !== "SUCCEEDED") {
        setMessage(`Ingest failed: ${job.error ?? "unknown error"}`);
        return;
      }
      setMessage(`Ingested ${job.rows_ingested} new bars`);
      onIngested();
    } catch (err) {
      setMessage(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <details className="ingest-panel">
      <summary>Import CSV bars for this series</summary>
      <form onSubmit={submit} className="ingest-form">
        <label>
          From <input type="date" value={from} onChange={(e) => setFrom(e.target.value)} required />
        </label>
        <label>
          To <input type="date" value={to} onChange={(e) => setTo(e.target.value)} required />
        </label>
        <button type="submit" disabled={gate.disabled || busy || !instrumentId} title={gate.hint ?? undefined}>
          {busy ? "Importing..." : `Import ${timeframe} CSV`}
        </button>
        {gate.hint !== null && <span className="small">{gate.hint}</span>}
        <span className="muted small">
          A synthetic series is provisioned automatically. CSV rows are added only at timestamps that
          have no candle yet.
        </span>
      </form>
      {message && <div className="small">{message}</div>}
    </details>
  );
}
