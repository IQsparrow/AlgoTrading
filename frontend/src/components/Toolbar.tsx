import { useState, type FormEvent } from "react";
import type { Instrument, Timeframe } from "../api/types";
import { TIMEFRAMES } from "../api/types";
import { timeframeLabel } from "../lib/market";
import { CalendarDays, Radio } from "lucide-react";
import { Badge } from "./ui/Badge";
import { Button } from "./ui/Button";
import { StatusPill } from "./ui/StatusPill";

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
          <Button
            key={tf}
            type="button"
            className={`tf-btn${tf === timeframe ? " active" : ""}`}
            aria-pressed={tf === timeframe}
            onClick={() => onTimeframe(tf)}
          >
            {timeframeLabel(tf)}
          </Button>
        ))}
      </div>

      <form className="goto" onSubmit={submitDate}>
        <input
          type="date"
          aria-label="Go to date (IST)"
          value={gotoDate}
          onChange={(e) => setGotoDate(e.target.value)}
        />
        <Button type="submit" disabled={!gotoDate} aria-label="Go to date" title="Go to date">
          <CalendarDays size={16} aria-hidden="true" /> Go
        </Button>
        <Button
          type="button"
          className={mode === "latest" ? "active" : ""}
          onClick={onLatest}
        >
          <Radio size={16} aria-hidden="true" /> Latest
        </Button>
      </form>

      <div className="badges">
        {marketOpen !== null && (
          <StatusPill tone={marketOpen ? "green" : "grey"}>
            {marketOpen ? "Market open" : "Market closed"}
          </StatusPill>
        )}
        {source && (
          <Badge variant={source.synthetic || source.label.includes("SYNTHETIC") ? "synthetic" : "real"}>{source.label}</Badge>
        )}
      </div>
    </header>
  );
}
