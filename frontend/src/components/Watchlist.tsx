import { useEffect, useState } from "react";
import { apiRequest, errorMessage } from "../api/client";
import type { Instrument } from "../api/types";
import { instrumentsUrl } from "../lib/market";

const SEGMENTS = ["ALL", "IDX", "EQ", "FUT", "OPT"] as const;
type SegmentFilter = (typeof SEGMENTS)[number];
const DEFAULT_SYMBOL = "NIFTY 50";
const SEARCH_DEBOUNCE_MS = 250;

interface Props {
  selectedId: string;
  onSelect: (instrument: Instrument) => void;
}

export function Watchlist({ selectedId, onSelect }: Props) {
  const [query, setQuery] = useState("");
  const [segment, setSegment] = useState<SegmentFilter>("ALL");
  const [items, setItems] = useState<Instrument[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Initial selection: NIFTY 50 when present, otherwise the first index.
  useEffect(() => {
    if (selectedId) {
      return;
    }
    let active = true;
    apiRequest<Instrument[]>(instrumentsUrl("", "IDX", 50))
      .then((list) => {
        if (!active) {
          return;
        }
        const pick = list.find((i) => i.symbol === DEFAULT_SYMBOL) ?? list[0];
        if (pick) {
          onSelect(pick);
        }
      })
      .catch((err: unknown) => {
        if (active) {
          setError(errorMessage(err));
        }
      });
    return () => {
      active = false;
    };
    // Runs until something is selected; onSelect is stable enough for a one-time pick.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedId]);

  useEffect(() => {
    let active = true;
    setLoading(true);
    const timer = window.setTimeout(
      () => {
        apiRequest<Instrument[]>(instrumentsUrl(query, segment))
          .then((list) => {
            if (active) {
              setItems(list);
              setError(null);
            }
          })
          .catch((err: unknown) => {
            if (active) {
              setError(errorMessage(err));
            }
          })
          .finally(() => {
            if (active) {
              setLoading(false);
            }
          });
      },
      query ? SEARCH_DEBOUNCE_MS : 0,
    );
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [query, segment]);

  return (
    <aside className="watchlist">
      <div className="panel-title">Instruments</div>
      <input
        className="search"
        type="search"
        placeholder="Search symbol or name"
        aria-label="Search instruments"
        value={query}
        onChange={(e) => setQuery(e.target.value)}
      />
      <div className="chip-row" role="group" aria-label="Segment">
        {SEGMENTS.map((s) => (
          <button
            key={s}
            type="button"
            className={`chip${s === segment ? " active" : ""}`}
            aria-pressed={s === segment}
            onClick={() => setSegment(s)}
          >
            {s}
          </button>
        ))}
      </div>
      <div className="muted small">{loading ? "Searching..." : `${items.length} shown`}</div>
      {error && (
        <div role="alert" className="error">
          {error}
        </div>
      )}
      <ul className="instrument-list">
        {items.map((i) => (
          <li key={i.id}>
            <button
              type="button"
              className={`instrument-row${i.id === selectedId ? " selected" : ""}`}
              onClick={() => onSelect(i)}
            >
              <span className="sym">{i.symbol}</span>
              <span className="seg">{i.segment}</span>
              {i.expiry_date && <span className="seg">{i.expiry_date}</span>}
              {i.data_source === "synthetic" && <span className="seg">SYNTHETIC</span>}
              <span className="name">{i.name}</span>
            </button>
          </li>
        ))}
      </ul>
    </aside>
  );
}
