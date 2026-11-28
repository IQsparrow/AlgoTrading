import { useEffect, useState } from "react";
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
  return `${i.symbol} ${i.segment}${expiry}${badge}`;
}

/** Search-based instrument picker (D44). The list is the search result, not the first 200 symbols. */
export function InstrumentPicker({ label = "Instrument", selected, onSelect, disabled = false, placeholder }: Props) {
  const [query, setQuery] = useState("");
  const [items, setItems] = useState<Instrument[]>([]);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    const timer = window.setTimeout(() => {
      apiRequest<Instrument[]>(instrumentsUrl(query, "ALL"))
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
  }, [query]);

  const options = selected && !items.some((i) => i.id === selected.id) ? [selected, ...items] : items;

  return (
    <label>
      {label}
      <input
        type="search"
        aria-label={`${label} search`}
        disabled={disabled}
        placeholder="Search symbol"
        value={query}
        onChange={(e) => setQuery(e.target.value)}
      />
      <select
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
      {error && <span className="bt-error">{error}</span>}
    </label>
  );
}
