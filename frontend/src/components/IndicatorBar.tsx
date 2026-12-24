import type { ChartTimeframe } from "../api/types";
import { timeframeSeconds } from "../lib/candles";
import { chartTimeframeLabel, sortTimeframes, TIMEFRAME_GROUPS } from "../lib/chartTimeframes";
import { PANES, OVERLAYS, type PaneDef } from "../lib/indicators";
import { Button } from "./ui/Button";

interface Props {
  enabled: string[];
  pane: PaneDef["id"] | null;
  chartTimeframe: ChartTimeframe;
  overlayTf: ChartTimeframe | null;
  onToggle: (id: string) => void;
  onPane: (id: PaneDef["id"] | null) => void;
  onOverlayTf: (tf: ChartTimeframe | null) => void;
}

/** Overlay toggles, overlay timeframe, and the oscillator pane selector. */
export function IndicatorBar({
  enabled,
  pane,
  chartTimeframe,
  overlayTf,
  onToggle,
  onPane,
  onOverlayTf,
}: Props) {
  const higher = sortTimeframes(TIMEFRAME_GROUPS.flatMap((g) => g.items)).filter((tf) => timeframeSeconds(tf) > timeframeSeconds(chartTimeframe));
  return (
    <div className="tools-group">
      <div className="chip-row" role="group" aria-label="Overlays">
        {OVERLAYS.map((overlay) => {
          const on = enabled.includes(overlay.id);
          return (
            <Button
              key={overlay.id}
              type="button"
              className={`chip${on ? " active" : ""}`}
              aria-pressed={on}
              onClick={() => onToggle(overlay.id)}
            >
              {overlay.label}
            </Button>
          );
        })}
      </div>
      <label className="pane-select">
        <span className="muted small">Overlay TF</span>
        <select
          aria-label="Overlay timeframe"
          value={overlayTf ?? ""}
          onChange={(e) => onOverlayTf(e.target.value === "" ? null : (e.target.value as ChartTimeframe))}
        >
          <option value="">Chart</option>
          {higher.map((tf) => (
            <option key={tf} value={tf}>
              {chartTimeframeLabel(tf)}
            </option>
          ))}
        </select>
      </label>
      <label className="pane-select">
        <span className="muted small">Oscillator</span>
        <select
          aria-label="Oscillator pane"
          value={pane ?? ""}
          onChange={(e) => onPane(e.target.value === "" ? null : (e.target.value as PaneDef["id"]))}
        >
          <option value="">None</option>
          {PANES.map((p) => (
            <option key={p.id} value={p.id}>
              {p.label}
            </option>
          ))}
        </select>
      </label>
    </div>
  );
}
