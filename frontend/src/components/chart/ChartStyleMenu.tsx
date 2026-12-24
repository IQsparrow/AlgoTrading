import { useCallback, useId, useRef, useState } from "react";
import { CandlestickChart } from "lucide-react";
import { CHART_TYPE_LABELS, CHART_TYPES, SCALE_LABELS, SCALE_MODES, type ChartStyle } from "../../lib/chartStyle";
import { useDismiss } from "./useDismiss";

interface Props {
  style: ChartStyle;
  onChange: (style: ChartStyle) => void;
}

/** Chart type (candles, hollow, Heikin Ashi, bars, line, area, baseline), price scale and volume profile. Display only. */
export function ChartStyleMenu({ style, onChange }: Props) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDetailsElement | null>(null);
  const name = useId();
  const close = useCallback(() => setOpen(false), []);
  useDismiss(ref, open, close);

  return (
    <details ref={ref} className="tf-more chart-style" open={open} onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary aria-label={`Chart style: ${CHART_TYPE_LABELS[style.type]}`} title="Chart style and scale">
        <CandlestickChart size={16} aria-hidden="true" /> <span className="chart-style-name">{CHART_TYPE_LABELS[style.type]}</span>
      </summary>
      {open && (
        <div className="tf-menu chart-style-menu" role="group" aria-label="Chart style">
          <fieldset>
            <legend>Chart type</legend>
            {CHART_TYPES.map((type) => (
              <label key={type}>
                <input type="radio" name={`${name}-type`} checked={style.type === type} onChange={() => onChange({ ...style, type })} />
                {CHART_TYPE_LABELS[type]}
              </label>
            ))}
          </fieldset>
          <fieldset>
            <legend>Price scale</legend>
            {SCALE_MODES.map((scale) => (
              <label key={scale}>
                <input type="radio" name={`${name}-scale`} checked={style.scale === scale} onChange={() => onChange({ ...style, scale })} />
                {SCALE_LABELS[scale]}
              </label>
            ))}
            <label>
              <input type="checkbox" checked={style.invert} onChange={(e) => onChange({ ...style, invert: e.target.checked })} />
              Invert scale
            </label>
          </fieldset>
          <fieldset>
            <legend>Volume</legend>
            <label>
              <input type="checkbox" checked={style.volumeProfile} onChange={(e) => onChange({ ...style, volumeProfile: e.target.checked })} />
              Volume profile
            </label>
            {style.volumeProfile && <p className="ui-field-hint">Volume at each price for the bars on screen, estimated from bars. The brightest row traded the most; the stronger band holds 70% of the volume.</p>}
          </fieldset>
          {style.type === "heikin" && <p className="ui-field-hint">Heikin Ashi changes how candles look only. Prices, fills and backtests stay real.</p>}
        </div>
      )}
    </details>
  );
}
