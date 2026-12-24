import { useState, type FormEvent } from "react";
import type { ChartTimeframe, Instrument } from "../api/types";
import type { ChartStyle } from "../lib/chartStyle";
import { ChartStyleMenu } from "./chart/ChartStyleMenu";
import { TimeframeMenu } from "./chart/TimeframeMenu";
import { useFavouriteTimeframes } from "./chart/useFavouriteTimeframes";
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
  timeframe: ChartTimeframe;
  chartStyle: ChartStyle;
  mode: "latest" | "history";
  marketOpen: boolean | null;
  source: Source | null;
  onTimeframe: (tf: ChartTimeframe) => void;
  onChartStyle: (style: ChartStyle) => void;
  onGoToDate: (date: string) => void;
  onLatest: () => void;
}

export function Toolbar({
  instrument,
  timeframe,
  chartStyle,
  mode,
  marketOpen,
  source,
  onTimeframe,
  onChartStyle,
  onGoToDate,
  onLatest,
}: Props) {
  const [gotoDate, setGotoDate] = useState("");
  const { favourites, toggle } = useFavouriteTimeframes();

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

      <TimeframeMenu timeframe={timeframe} favourites={favourites} onTimeframe={onTimeframe} onToggleFavourite={toggle} />
      <ChartStyleMenu style={chartStyle} onChange={onChartStyle} />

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
