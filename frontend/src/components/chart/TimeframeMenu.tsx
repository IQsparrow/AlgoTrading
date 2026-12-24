import { useCallback, useRef, useState, type FormEvent } from "react";
import { ChevronDown, Star } from "lucide-react";
import type { ChartTimeframe } from "../../api/types";
import {
  chartTimeframeLabel, chartTimeframeName, customTimeframe, MAX_HOURS, MAX_MINUTES, TIMEFRAME_GROUPS, type CustomUnit,
} from "../../lib/chartTimeframes";
import { Button } from "../ui/Button";
import { useDismiss } from "./useDismiss";

interface Props {
  timeframe: ChartTimeframe;
  favourites: ChartTimeframe[];
  onTimeframe: (tf: ChartTimeframe) => void;
  onToggleFavourite: (tf: ChartTimeframe) => void;
}

/**
 * The quick row of starred timeframes, plus a menu with every timeframe (minutes, hours, days) and a custom one.
 * The current timeframe stays in the row even when it is not starred, so the row always shows what is on screen.
 */
export function TimeframeMenu({ timeframe, favourites, onTimeframe, onToggleFavourite }: Props) {
  const [open, setOpen] = useState(false);
  const [amount, setAmount] = useState("");
  const [unit, setUnit] = useState<CustomUnit>("minutes");
  const [error, setError] = useState<string | null>(null);
  const ref = useRef<HTMLDetailsElement | null>(null);
  const close = useCallback(() => setOpen(false), []);
  useDismiss(ref, open, close);

  const quick = favourites.includes(timeframe) ? favourites : [...favourites, timeframe];

  function pick(tf: ChartTimeframe) {
    onTimeframe(tf);
    setOpen(false);
  }

  function submitCustom(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const result = customTimeframe(amount, unit);
    if ("error" in result) {
      setError(result.error);
      return;
    }
    setError(null);
    setAmount("");
    pick(result.code);
  }

  return (
    <div className="tf-picker">
      <div className="tf-group" role="group" aria-label="Timeframe">
        {quick.map((tf) => (
          <Button
            key={tf}
            type="button"
            className={`tf-btn${tf === timeframe ? " active" : ""}`}
            aria-pressed={tf === timeframe}
            aria-label={chartTimeframeName(tf)}
            title={chartTimeframeName(tf)}
            onClick={() => onTimeframe(tf)}
          >
            {chartTimeframeLabel(tf)}
          </Button>
        ))}
      </div>
      <details ref={ref} className="tf-more" open={open} onToggle={(e) => setOpen(e.currentTarget.open)}>
        <summary aria-label="All timeframes" title="All timeframes">
          <ChevronDown size={16} aria-hidden="true" />
        </summary>
        {open && (
          <div className="tf-menu" role="group" aria-label="All timeframes">
            {TIMEFRAME_GROUPS.map((group) => (
              <section key={group.label} className="tf-menu-group" aria-label={group.label}>
                <h4>{group.label}</h4>
                <ul>
                  {group.items.map((tf) => {
                    const starred = favourites.includes(tf);
                    return (
                      <li key={tf} className={tf === timeframe ? "active" : ""}>
                        <button type="button" className="tf-menu-pick" aria-pressed={tf === timeframe} onClick={() => pick(tf)}>
                          {chartTimeframeName(tf)}
                        </button>
                        <button
                          type="button"
                          className={`tf-star${starred ? " on" : ""}`}
                          aria-pressed={starred}
                          aria-label={`${starred ? "Remove" : "Add"} ${chartTimeframeName(tf)} ${starred ? "from" : "to"} the quick row`}
                          title={starred ? "Remove from the quick row" : "Add to the quick row"}
                          onClick={() => onToggleFavourite(tf)}
                        >
                          <Star size={14} aria-hidden="true" fill={starred ? "currentColor" : "none"} />
                        </button>
                      </li>
                    );
                  })}
                </ul>
              </section>
            ))}
            <form className="tf-custom" onSubmit={submitCustom} aria-label="Custom timeframe" noValidate>
              <h4>Custom</h4>
              <div className="tf-custom-row">
                <input
                  type="number"
                  inputMode="numeric"
                  min={1}
                  max={unit === "hours" ? MAX_HOURS : MAX_MINUTES}
                  aria-label="Custom timeframe length"
                  placeholder={unit === "hours" ? `1 to ${MAX_HOURS}` : `1 to ${MAX_MINUTES}`}
                  value={amount}
                  onChange={(e) => setAmount(e.target.value)}
                />
                <select aria-label="Custom timeframe unit" value={unit} onChange={(e) => setUnit(e.target.value as CustomUnit)}>
                  <option value="minutes">minutes</option>
                  <option value="hours">hours</option>
                </select>
                <Button type="submit" disabled={amount.trim() === ""}>Show</Button>
              </div>
              {error && <p className="caption tf-error" role="alert">{error}</p>}
              <p className="caption">Bars start at 09:15 IST each day.</p>
            </form>
          </div>
        )}
      </details>
    </div>
  );
}
