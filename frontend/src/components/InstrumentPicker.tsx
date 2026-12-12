import { useEffect, useId, useState } from "react";
import { apiRequest, errorMessage } from "../api/client";
import type { Instrument } from "../api/types";
import { instrumentsUrl } from "../lib/market";

const SEARCH_DEBOUNCE_MS = 250;

interface Props {
  label?: string;
  selected: Instrument | null;
  onSelect: (instrument: Instrument) => void;
  disabled?: boolean;
  /** When set and nothing is selected, the list starts on this entry instead of silently showing the first symbol. */
  placeholder?: string;
}

function optionLabel(i: Instrument): string {
  const expiry = i.expiry_date ? ` ${i.expiry_date}` : "";
  const badge = i.data_source === "synthetic" ? " SYNTHETIC" : "";
  const tradable = i.tradable === false ? " (not tradable)" : "";
  return `${i.symbol} ${i.segment}${expiry}${badge}${tradable}`;
}

const SEGMENTS = [
  { value: "ALL", label: "All segments" },
  { value: "IDX", label: "Indices" },
  { value: "EQ", label: "Equity" },
  { value: "FUT", label: "Futures" },
  { value: "OPT", label: "Options" },
];

/** Search-based instrument picker (D44). The list is the search result, not the first 200 symbols; the segment filter reaches every index. */
export function InstrumentPicker({ label = "Instrument", selected, onSelect, disabled = false, placeholder }: Props) {
  const [query, setQuery] = useState("");
  const [segment, setSegment] = useState("ALL");
  const [items, setItems] = useState<Instrument[]>([]);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    const timer = window.setTimeout(() => {
      apiRequest<Instrument[]>(instrumentsUrl(query, segment))
        .then((list) => {
          if (active) {
            setItems(list);
            setError("");
          }
        })
        .catch((err: unknown) => {
          if (active) {
            setError(errorMessage(err));
          }
        });
    }, query ? SEARCH_DEBOUNCE_MS : 0);
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [query, segment]);

  const resultId = useId();
  const options = selected && !items.some((i) => i.id === selected.id) ? [selected, ...items] : items;

  return (
    <div className="ui-field instrument-picker">
      <label htmlFor={resultId}>{label}</label>
      <div className="instrument-picker-controls">
        <div className="instrument-picker-search">
          <select aria-label={`${label} segment`} disabled={disabled} value={segment} onChange={(e) => setSegment(e.target.value)}>
            {SEGMENTS.map((s) => (
              <option key={s.value} value={s.value}>{s.label}</option>
            ))}
          </select>
          <input
            type="search"
            aria-label={`${label} search`}
            disabled={disabled}
            placeholder="Search symbol"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </div>
        <select
          id={resultId}
          aria-label={label}
          disabled={disabled}
          value={selected?.id ?? ""}
          onChange={(e) => {
            const found = options.find((i) => i.id === e.target.value);
            if (found) {
              onSelect(found);
            }
          }}
        >
          {options.length === 0 && <option value="">(no matches)</option>}
          {options.length > 0 && placeholder && !selected && <option value="" disabled>{placeholder}</option>}
          {options.map((i) => (
            <option key={i.id} value={i.id}>
              {optionLabel(i)}
            </option>
          ))}
        </select>
      </div>
      {error && <span className="bt-error">{error}</span>}
    </div>
  );
}
