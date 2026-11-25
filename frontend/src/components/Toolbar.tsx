import { useState, type FormEvent } from "react";
import type { Instrument, Timeframe } from "../api/types";
import { TIMEFRAMES } from "../api/types";
import { timeframeLabel } from "../lib/market";

interface Source {
  label: string;
  synthetic: boolean;
}

interface Props {
  instrument: Instrument | null;
  timeframe: Timeframe;
  mode: "latest" | "history";
  marketOpen: boolean | null;
  source: Source | null;
  onTimeframe: (tf: Timeframe) => void;
  onGoToDate: (date: string) => void;
  onLatest: () => void;
}

export function Toolbar({
  instrument,
  timeframe,
  mode,
  marketOpen,
  source,
  onTimeframe,
  onGoToDate,
  onLatest,
}: Props) {
  const [gotoDate, setGotoDate] = useState("");

  function submitDate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (gotoDate) {
      onGoToDate(gotoDate);
    }
  }

  return (
    <header className="toolbar">
      <div className="symbol-block">
        <span className="symbol">{instrument?.symbol ?? "..."}</span>
        <span className="muted small">{instrument?.name ?? ""}</span>
      </div>

      <div className="tf-group" role="group" aria-label="Timeframe">
        {TIMEFRAMES.map((tf) => (
          <button
            key={tf}
            type="button"
            className={`tf-btn${tf === timeframe ? " active" : ""}`}
            aria-pressed={tf === timeframe}
            onClick={() => onTimeframe(tf)}
          >
            {timeframeLabel(tf)}
          </button>
        ))}
      </div>

      <form className="goto" onSubmit={submitDate}>
        <input
          type="date"
          aria-label="Go to date (IST)"
          value={gotoDate}
          onChange={(e) => setGotoDate(e.target.value)}
        />
        <button type="submit" disabled={!gotoDate}>
          Go
        </button>
        <button
          type="button"
          className={mode === "latest" ? "active" : ""}
          onClick={onLatest}
        >
          Latest
        </button>
      </form>

      <div className="badges">
        {marketOpen !== null && (
          <span className={`pill ${marketOpen ? "live" : "closed"}`}>
            {marketOpen ? "LIVE" : "CLOSED"}
          </span>
        )}
        {source && (
          <span className={`pill ${source.synthetic ? "synthetic" : "data"}`}>{source.label}</span>
        )}
      </div>
    </header>
  );
}
